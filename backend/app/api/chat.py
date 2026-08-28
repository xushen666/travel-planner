"""对话路由（ticket 04）：POST /api/chat 统一入口（问答 + 规划双闭环）。

挂载到 api_router（app/api/__init__.py，prefix="/api"），
路由经 request.app.state 读取配置与已建 Agent 实例，避免与配置耦合。

- Agent 懒加载：首次请求时经 build_travel_agent 构建并缓存到
  app.state.agent（缺密钥 → 503 可读错误，不崩溃）；
- 错误契约（spec.md）：message 非空 / role 合法由 Pydantic 校验（422）；
  模型/工具/检索能力不可用 → 503 可读结构；其余异常 → 全局 500 统一结构。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.agents.tools import ToolUnavailableError
from app.agents.travel_agent import TravelAgent, build_travel_agent_async
from app.config import Settings
from app.logging_conf import logger
from app.models.factory import MissingApiKeyError
from app.models.schemas import ChatRequest, ChatResponse
from app.services.budget_service import BudgetError
from app.services.vector_store import KnowledgeBaseEmptyError

chat_router = APIRouter(prefix="/chat", tags=["chat"])


@chat_router.post("", response_model=ChatResponse)
async def chat(body: ChatRequest, request: Request) -> ChatResponse:
    """统一对话入口（异步）：history + 新消息 → Agent → {answer, trace, scenario}。

    Agent 执行必须异步（MCP 工具仅支持 ainvoke），故端点用 async def。
    """
    agent = await _get_agent(request.app)
    messages = _build_messages(body)
    try:
        result = await agent.execute_async(messages)
    except (MissingApiKeyError, ToolUnavailableError, KnowledgeBaseEmptyError) as exc:
        # 能力不可用（缺密钥/服务未就绪/知识库为空）→ 503 可读结构
        logger.error("对话处理失败（能力不可用）: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except BudgetError as exc:
        # 业务参数错误 → 422 可读结构
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(result, dict):
        return ChatResponse(**result)
    return ChatResponse(
        answer=result.answer,
        trace=result.trace,
        scenario=result.scenario,
    )


async def _get_agent(app: Any) -> TravelAgent:
    """取应用级 Agent（懒加载，异步）：缺省时按配置构建并缓存。

    必须异步：MCP 工具加载（load_mcp_tools_async）不能在事件循环内用
    asyncio.run 驱动（RuntimeError），故构建链路整体异步化。

    抛出:
        HTTPException(503): 缺模型密钥（DEEPSEEK_API_KEY）无法创建 Agent。
    """
    agent: TravelAgent | None = getattr(app.state, "agent", None)
    if agent is None:
        settings: Settings = app.state.settings
        try:
            agent = await build_travel_agent_async(settings)
        except MissingApiKeyError as exc:
            logger.error("创建 Agent 失败（能力不可用）: %s", exc)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        app.state.agent = agent
        logger.info("Agent 已按配置懒加载: provider=%s", settings.external_provider)
    return agent


def _build_messages(body: ChatRequest) -> list[BaseMessage]:
    """拼接对话消息：history（user→Human / assistant→AI）+ 新消息（Human）。"""
    messages: list[BaseMessage] = []
    for item in body.history or []:
        if item.role == "user":
            messages.append(HumanMessage(content=item.content))
        else:
            messages.append(AIMessage(content=item.content))
    messages.append(HumanMessage(content=body.message))
    return messages
