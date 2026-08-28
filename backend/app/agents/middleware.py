"""智旅通 TravelMate Agent 中间件（ticket 04，ADR-0001 动态提示词切换）。

复用 ticket 01 的统一日志（travelmate logger）：
- @wrap_tool_call monitor_tool：记录工具名/入参/结果摘要；检测到
  fill_context_for_plan 调用时置 runtime.context["plan"]=True（场景开关）；
- @before_model log_before_model：记录消息数与最后一条消息类型；
- @dynamic_prompt scenario_prompt_switch：context["plan"] 为真时返回规划
  提示词，否则返回问答提示词（场景提示词切换，见 CONTEXT.md）。

提示词文本经 build_middleware(prompt_dir) 从 data/prompts/ 读取
（qa_prompt.txt / plan_prompt.txt 是本 ticket 交付物），按需闭包注入。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from langchain.agents.middleware import AgentMiddleware, before_model, dynamic_prompt, wrap_tool_call
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from app.logging_conf import logger

# 工具结果摘要长度上限（结果摘要 = 工具结果截断文本，防止日志/轨迹膨胀）
_RESULT_SUMMARY_MAX = 120


def _summarize_tool_result(result: ToolMessage | Command[Any]) -> str:
    """工具结果摘要：取 ToolMessage 文本（截断），Command 无法摘要时给占位。"""
    content = getattr(result, "content", None)
    if isinstance(content, str):
        text = content
    elif content is None:
        text = ""
    else:
        text = str(content)
    text = " ".join(text.split())
    if len(text) > _RESULT_SUMMARY_MAX:
        text = text[:_RESULT_SUMMARY_MAX] + "…"
    return text


@wrap_tool_call
async def monitor_tool(
    request: ToolCallRequest,
    handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
) -> ToolMessage | Command[Any]:
    """工具调用监控（异步实现，真实冒烟缺陷修复）：记录工具名/入参/结果摘要；
    fill_context_for_plan 置位场景。

    必须为 async 的原因：MCP 工具（StructuredTool）仅支持异步调用；若中间件为
    同步实现，langgraph 异步工具节点会回退到"同步中间件 + 同步工具执行"
    （tool_node._arun_one），对异步工具抛出 NotImplementedError。

    实现（ADR-0001）：fill_context_for_plan 是"场景开关"工具，被调用即
    表示进入行程规划闭环；此处把 runtime.context["plan"] 置 True，
    后续模型的 system 提示词经 scenario_prompt_switch 切换到规划提示词。
    """
    name = str(request.tool_call.get("name", ""))
    args = request.tool_call.get("args") or {}
    logger.info("工具调用: %s args=%s", name, args)
    result = await handler(request)
    logger.info("工具结果: %s -> %s", name, _summarize_tool_result(result))

    if name == "fill_context_for_plan":
        context = getattr(request.runtime, "context", None)
        if isinstance(context, dict):
            context["plan"] = True

    return result


@before_model
async def log_before_model(state: dict[str, Any], runtime: Any) -> None:
    """模型调用前日志（异步实现，与异步执行链路一致）：记录消息数与最后一条消息类型。"""
    messages = state.get("messages", [])
    last = messages[-1] if messages else None
    logger.info(
        "模型调用前: messages=%d last_type=%s",
        len(messages),
        getattr(last, "type", "none"),
    )


def make_scenario_prompt_switch(qa_prompt: str, plan_prompt: str) -> AgentMiddleware:
    """构造场景提示词切换中间件（闭包注入两套提示词文本）。

    返回:
        dynamic_prompt 中间件（异步实现）：context["plan"] 为真 → plan_prompt，
        否则 → qa_prompt。
    """

    @dynamic_prompt
    async def scenario_prompt_switch(request: Any) -> str:
        context = getattr(request.runtime, "context", None) or {}
        return plan_prompt if context.get("plan") else qa_prompt

    return scenario_prompt_switch


def build_middleware(prompt_dir: Path) -> list[AgentMiddleware]:
    """按提示词目录装配三个中间件（monitor_tool / log_before_model / 场景切换）。

    参数:
        prompt_dir: data/prompts 目录（qa_prompt.txt / plan_prompt.txt）。
    抛出:
        FileNotFoundError: 提示词文件缺失时（提示词是契约，缺失即装配失败）。
    """
    prompt_dir = Path(prompt_dir)
    qa_prompt = (prompt_dir / "qa_prompt.txt").read_text(encoding="utf-8")
    plan_prompt = (prompt_dir / "plan_prompt.txt").read_text(encoding="utf-8")
    return [
        monitor_tool,
        log_before_model,
        make_scenario_prompt_switch(qa_prompt, plan_prompt),
    ]
