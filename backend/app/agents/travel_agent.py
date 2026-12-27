"""智旅通 TravelMate 单 Agent（ticket 04，ADR-0001）。

- create_agent(model, tools, middleware) -> TravelAgent：包一层 langchain
  create_agent（单 Agent 实例，工具循环直到模型不再调用工具）；
- TravelAgent.execute(messages) -> AgentResult：运行 agent.invoke，
  从消息历史提取最终 AIMessage 文本与工具调用链（trace：工具名/入参/
  结果摘要），并判定场景（qa | plan）；
- build_travel_agent(settings, ...)：API 层装配入口——模型经工厂创建
  （缺密钥抛 MissingApiKeyError，由调用方降级）、工具 = 原生 + MCP、
  中间件 = 场景提示词切换（qa_prompt.txt / plan_prompt.txt）。

领域词汇：旅行知识问答 / 行程规划 两个闭环共用统一入口（CONTEXT.md）。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Sequence

from langchain.agents import create_agent as _langchain_create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import BaseTool

from app.agents.middleware import build_middleware
from app.agents.tools import build_native_tools, load_mcp_tools, load_mcp_tools_async
from app.config import Settings
from app.logging_conf import logger
from app.models.factory import MissingApiKeyError, create_chat_model
from app.services.rag_service import RagService
from app.services.vector_store import VectorStoreService

# 工具轨迹结果摘要长度上限（结果摘要 = 结果截断文本）
_TRACE_RESULT_MAX = 120


@dataclass
class AgentResult:
    """一次对话执行的输出（契约：{answer, trace, scenario}）。"""

    answer: str
    trace: list[dict[str, Any]] = field(default_factory=list)
    scenario: str = "qa"


def _summarize_content(content: Any) -> str:
    """把工具结果内容转单行文本摘要（截断，JSON 安全）。"""
    if isinstance(content, str):
        text = content
    elif content is None:
        text = ""
    else:
        text = json.dumps(content, ensure_ascii=False)
    text = " ".join(text.split())
    if len(text) > _TRACE_RESULT_MAX:
        text = text[:_TRACE_RESULT_MAX] + "…"
    return text


def _amap_summary(name: str, content: Any) -> str:
    """只处理高德的用户可见摘要，保留模型使用的完整工具消息。"""
    raw = content
    if isinstance(raw, list):
        raw = next((b.get("text") for b in raw if isinstance(b, dict)
                    and b.get("type") == "text"), None)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = None
    if not isinstance(raw, dict) or "error" in raw:
        return "高德查询失败或返回格式异常"
    if name == "maps_weather":
        forecasts = raw.get("forecasts")
        if isinstance(forecasts, list) and forecasts and isinstance(forecasts[0], dict):
            day = forecasts[0]
            if all(day.get(k) for k in ("date", "dayweather", "nightweather")):
                return _summarize_content(
                    f"{raw.get('city', '')} · {len(forecasts)} 天预报 · {day['date']} "
                    f"白天{day['dayweather']}，夜间{day['nightweather']}"
                )
    elif isinstance(raw.get("pois"), list):
        names = [p["name"] for p in raw["pois"] if isinstance(p, dict)
                 and isinstance(p.get("name"), str) and p["name"].strip()]
        if not names:
            return "未找到匹配地点"
        return _summarize_content(f"返回 {len(names)} 个地点 · " + "、".join(names[:3]))
    return "高德查询失败或返回格式异常"


def extract_trace(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    """从消息历史提取工具调用链（trace: 工具名/入参/结果摘要）。

    以 AIMessage.tool_calls 为调用记录，按 tool_call_id 匹配对应
    ToolMessage 的结果摘要；未匹配到结果时给占位（例如调用被中断）。
    """
    trace: list[dict[str, Any]] = []
    results = {
        tm.tool_call_id: tm
        for tm in messages
        if isinstance(tm, ToolMessage)
    }
    for msg in messages:
        if not isinstance(msg, AIMessage):
            continue
        for call in msg.tool_calls or []:
            tool_message = results.get(call.get("id", ""))
            name = str(call.get("name", ""))
            if tool_message is None:
                result = "（无工具结果）"
            elif name in {"maps_weather", "maps_text_search"}:
                result = _amap_summary(name, tool_message.content)
            else:
                result = _summarize_content(tool_message.content)
            trace.append(
                {
                    "name": name,
                    "args": call.get("args", {}) or {},
                    "result": result,
                }
            )
    return trace


def extract_answer(messages: list[BaseMessage]) -> str:
    """提取最终回答：最后一条不带工具调用的 AIMessage 文本。"""
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and not msg.tool_calls:
            text = str(msg.content) if msg.content else ""
            return text if text.strip() else "（模型未返回有效文本，请补充信息后重试）"
    return "（未能生成回答，请重试）"


class TravelAgent:
    """单 Agent 双闭环执行器（问答 + 规划，共用统一入口）。"""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    async def execute_async(self, messages: list[BaseMessage]) -> AgentResult:
        """运行一次对话（异步）：agent.ainvoke → 提取 answer / trace / scenario。

        必须走异步路径的原因（真实冒烟发现的缺陷）：
        - langchain-mcp-adapters 生成的 StructuredTool 仅支持异步调用（ainvoke），
          同步调用直接抛 NotImplementedError；
        - 若中间件为同步实现，langgraph 异步工具节点会回退到"同步中间件 +
          同步工具执行"（tool_node._arun_one），同样触发该异常；
        - 因此本方法（ainvoke）与中间件（async 实现）必须成对使用。

        参数:
            messages: 完整对话消息列表（history + 新消息，BaseMessage）。
        """
        # runtime.context 初始为问答场景；fill_context_for_plan 被调用后
        # monitor_tool 中间件置位 context["plan"]=True → 切换到规划提示词
        output = await self._graph.ainvoke(
            {"messages": messages},
            context={"plan": False},
        )
        return self._finalize(output)

    def _finalize(self, output: dict[str, Any]) -> AgentResult:
        """从图输出提取 answer / trace / scenario（同步与异步共用）。"""
        history = list(output["messages"])
        trace = extract_trace(history)
        scenario = "plan" if any(item["name"] == "fill_context_for_plan" for item in trace) else "qa"
        logger.info(
            "对话完成: scenario=%s tools=%s answer_len=%d",
            scenario,
            [item["name"] for item in trace],
            len(extract_answer(history)),
        )
        return AgentResult(
            answer=extract_answer(history),
            trace=trace,
            scenario=scenario,
        )


def create_agent(
    model: BaseChatModel,
    tools: Sequence[BaseTool] | None = None,
    middleware: Sequence[AgentMiddleware] | None = None,
) -> TravelAgent:
    """创建单 Agent（包一层 langchain create_agent）。

    参数:
        model: 聊天模型（工厂创建或测试注入的假模型）。
        tools: 工具列表（原生 + MCP，或测试注入的工具替身）。
        middleware: 中间件列表（缺省仅含场景提示词切换装配；见 build_middleware）。
    """
    graph = _langchain_create_agent(
        model=model,
        tools=list(tools or []),
        middleware=list(middleware or []),
    )
    return TravelAgent(graph)


def _build_rag_service_or_none(settings: Settings) -> RagService | None:
    """尽力构建知识库问答服务；能力不可用时返回 None（不崩溃）。

    - 缺 DASHSCOPE_API_KEY → 无法创建向量库 → None；
    - 缺 DEEPSEEK_API_KEY → 无法创建总结模型 → None；
    调用 rag_summarize 工具时给出明确错误（ToolUnavailableError）。
    """
    try:
        store = VectorStoreService(settings)
    except MissingApiKeyError as exc:
        logger.warning("知识库问答不可用（跳过 rag_summarize 服务构建）: %s", exc)
        return None
    try:
        return RagService(vector_store=store)
    except MissingApiKeyError as exc:
        logger.warning("知识库问答不可用（跳过 rag_summarize 服务构建）: %s", exc)
        return None


def build_travel_agent(
    settings: Settings,
    *,
    model: BaseChatModel | None = None,
    rag_service: RagService | None = None,
    tools: list[BaseTool] | None = None,
    middleware: list[AgentMiddleware] | None = None,
) -> TravelAgent:
    """API 层装配入口（同步版，仅供同步上下文/测试）。

    真实运行链路必须走 build_travel_agent_async：同步版经 asyncio.run 驱动
    异步 MCP 加载，在事件循环内调用会抛 RuntimeError。
    """
    return asyncio.run(
        build_travel_agent_async(
            settings,
            model=model,
            rag_service=rag_service,
            tools=tools,
            middleware=middleware,
        )
    )


async def build_travel_agent_async(
    settings: Settings,
    *,
    model: BaseChatModel | None = None,
    rag_service: RagService | None = None,
    tools: list[BaseTool] | None = None,
    middleware: list[AgentMiddleware] | None = None,
) -> TravelAgent:
    """API 层装配入口（异步版，真实运行链路）。

    参数均可注入（测试注入假模型/假服务/假工具全离线）；缺省时：
    - model = create_chat_model(settings)（缺 DEEPSEEK_API_KEY 抛
      MissingApiKeyError，由调用方降级为 503 可读错误）；
    - rag_service = 尽力构建（不可用时 None，工具调用时明确报错）；
    - tools = 原生工具 + await load_mcp_tools_async（mock 离线 /
      amap 按 key 降级；异步加载避免 asyncio.run 在事件循环内运行）；
    - middleware = build_middleware(settings.prompts_dir)。
    """
    if model is None:
        model = create_chat_model(settings)
    if rag_service is None:
        rag_service = _build_rag_service_or_none(settings)
    if tools is None:
        tools = build_native_tools(rag_service) + await load_mcp_tools_async(settings)
    if middleware is None:
        middleware = build_middleware(settings.prompts_dir)
    return create_agent(model=model, tools=tools, middleware=middleware)
