"""智旅通 TravelMate Agent 工具层（ticket 04，ADR-0001/ADR-0002）。

工具清单（spec.md）：
- 原生工具：rag_summarize（旅行知识问答，调 rag_service）、
  estimate_budget（预算估算，调 budget_service 纯逻辑）、
  fill_context_for_plan（无业务逻辑的场景开关，配合 wrap_tool_call 中间件
  触发提示词切换）；
- MCP 工具（外部能力适配层）：mock（默认，本地纯函数包装，离线可用）/
  amap（uvx amap-mcp-server，MultiServerMCPClient stdio 加载）。

设计要点：
1. rag_service 可注入（None 表示知识库问答不可用，调用时抛
   ToolUnavailableError 明确报错而非静默）；测试注入假服务全离线验证；
2. mock MCP 工具 = 纯函数包装（不经 MCP 传输），离线直接可用；
   amap 模式经 MultiServerMCPClient 连接真实 server（需网络 + key），
   缺 key → warning 并回退加载 mock 工具（README「未配置 AMAP_API_KEY
   时保持 mock 模式」契约，review P1-2）；连接失败 → warning + 空列表
   （外部能力降级，原生工具与其余能力不受影响，不崩溃）；
3. MCP 客户端生命周期（review P0-2）：amap 客户端创建后登记到模块级
   注册表，应用关闭（lifespan 退出）时经 close_mcp_clients() 统一释放；
   加载失败路径立即释放并摘除登记，避免 stdio 子进程泄漏。
   langchain-mcp-adapters 0.1.x 移除了 MultiServerMCPClient 的
   async with / aclose 支持（见其 ASYNC_CONTEXT_MANAGER_ERROR），
   关闭路径收敛到本注册表，未来版本接入 aclose 时可平滑替换；
4. load_mcp_tools_async 供异步上下文（如 async lifespan）使用；
   load_mcp_tools 是同步包装（asyncio.run），供同步路由/启动钩子使用。
"""

from __future__ import annotations

import asyncio
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings
from app.logging_conf import logger
from app.services import budget_service, mock_mcp_server
from app.services.budget_service import BudgetError
from app.services.rag_service import RagService


class ToolUnavailableError(RuntimeError):
    """工具依赖不可用（缺密钥/服务未就绪）时抛出的明确错误。

    与通用 RuntimeError 区分，便于 API 层按"能力不可用"统一返回 503
    可读错误（spec.md：模型/工具/检索失败返回可读错误结构）。
    """


# ---------------------------------------------------------------------------
# 原生工具：依赖经参数注入（None = 能力不可用），测试可全离线
# ---------------------------------------------------------------------------


def build_native_tools(rag_service: RagService | None) -> list[BaseTool]:
    """构建 3 个原生工具（rag_summarize / estimate_budget / fill_context_for_plan）。

    参数:
        rag_service: 知识库问答服务；None 表示不可用（调用 rag_summarize
            时抛 ToolUnavailableError，提示配置密钥或先入库）。
    """

    @tool
    def rag_summarize(query: str) -> str:
        """基于知识库检索并总结旅行知识，回答用户的旅行知识问题（签证/攻略/安全/行李等）。"""
        if rag_service is None:
            raise ToolUnavailableError(
                "知识库问答不可用：缺少嵌入/聊天密钥或知识库未就绪。"
                "请先在 .env 配置 DEEPSEEK_API_KEY / DASHSCOPE_API_KEY 后重启服务，"
                "或调用 POST /api/kb/reload 完成入库后再试。"
            )
        return rag_service.summarize(query)

    @tool
    def estimate_budget(
        city: str,
        days: int,
        budget: float | None = None,
        travelers: int = 1,
    ) -> str:
        """估算行程预算（门票/交通/住宿/餐饮分项与合计），返回明细文本供行程方案引用。"""
        try:
            est = budget_service.estimate(
                city=city,
                days=days,
                budget=budget,
                travelers=travelers,
            )
        except BudgetError as exc:
            # 业务异常转可读文本还给模型（模型据此追问/修正），不中断 agent 循环
            return f"预算估算失败：{exc}（请检查参数后重试）"
        return (
            f"【预算估算】{est.city} {est.days} 天 × {est.travelers} 人\n"
            f"门票：{est.tickets} 元｜交通：{est.transport} 元｜"
            f"住宿：{est.lodging} 元｜餐饮：{est.food} 元\n"
            f"合计：{est.total} 元\n提示：{est.hint}"
        )

    @tool
    def fill_context_for_plan() -> str:
        """场景开关：确认用户需要行程规划时先调用本工具，随后调用天气/景点/酒店/预算工具生成行程方案。"""
        return "已切换至行程规划场景，请继续收集目的地/天数/预算/人数等参数并调用规划工具。"

    return [rag_summarize, estimate_budget, fill_context_for_plan]


# ---------------------------------------------------------------------------
# MCP 工具（ADR-0002 双模式）：mock 离线包装 | amap 真实 server
# ---------------------------------------------------------------------------


class HotelRequest(BaseModel):
    """模型侧的单晚房价上限与行程总预算分开校验。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    city: str = Field(min_length=1)
    nightly_budget: float | None = Field(
        default=None, ge=0, allow_inf_nan=False,
        description="用户明确给出的每晚房费上限（元）。只有全程预算时省略。",
    )


def build_mock_mcp_tools() -> list[BaseTool]:
    """把本地 mock MCP server 的 3 个纯函数包装为 BaseTool（离线可用）。

    本地模式直接调用 Python 函数。高德模式按服务端实际返回的工具清单动态加载。
    """

    @tool
    def get_weather(city: str) -> str:
        """查询指定城市的当前天气与近期天气概况，返回结构化中文文本。"""
        return mock_mcp_server.get_weather(city)

    @tool
    def search_attractions(city: str) -> str:
        """查询指定城市的推荐景点列表（名称/简介/门票/时长/热度）。"""
        return mock_mcp_server.search_attractions(city)

    @tool(args_schema=HotelRequest)
    def recommend_hotels(city: str, nightly_budget: float | None = None) -> str:
        """按城市推荐酒店。只有用户指定单晚房费上限时才传 nightly_budget。"""
        return mock_mcp_server.recommend_hotels(city, budget=nightly_budget)

    return [get_weather, search_attractions, recommend_hotels]


def _amap_client_config(settings: Settings) -> dict[str, dict[str, Any]]:
    """高德 MCP server 连接配置（uvx 启动，env 传入 AMAP_MAPS_API_KEY）。"""
    return {
        "amap": {
            "command": "uvx",
            "args": ["--with", "pydantic<2.13", "amap-mcp-server"],
            "env": {"AMAP_MAPS_API_KEY": settings.amap_api_key},
            "transport": "stdio",
        }
    }


# ---------------------------------------------------------------------------
# MCP 客户端生命周期管理（review P0-2）
# ---------------------------------------------------------------------------
# MultiServerMCPClient（langchain-mcp-adapters 0.1.x）移除了 async with /
# aclose 支持，客户端本体只在加载时持有连接配置、会话为每次调用临时创建；
# 但 stdio 子进程（uvx amap-mcp-server）的生命周期仍需要显式管理，否则
# 进程/应用退出时可能残留子进程。设计：客户端创建后登记，应用关闭时经
# close_mcp_clients() 统一释放；加载失败路径立即释放并摘除登记。

_MCP_CLIENTS: list[Any] = []


def register_mcp_client(client: Any) -> None:
    """登记一个已创建的 MCP 客户端（应用关闭时统一释放）。"""
    _MCP_CLIENTS.append(client)


def _unregister_client(client: Any) -> None:
    """把客户端从登记表摘除（失败路径立即释放后调用）。"""
    try:
        _MCP_CLIENTS.remove(client)
    except ValueError:
        pass


async def _dispose_client(client: Any) -> None:
    """best-effort 释放单个客户端：优先调用 aclose()，无则仅摘除登记。"""
    closer = getattr(client, "aclose", None)
    if closer is None:
        return
    try:
        await closer()
    except Exception as exc:  # noqa: BLE001 - 关闭失败不阻断应用退出
        logger.warning("关闭 MCP 客户端失败（忽略，不阻断退出）: %s", exc)


async def close_mcp_clients() -> None:
    """关闭全部已登记的 MCP 客户端（幂等，供 lifespan 关闭钩子调用）。

    逐出登记表后释放：重复调用不会重复关闭已释放的客户端。
    """
    while _MCP_CLIENTS:
        client = _MCP_CLIENTS.pop()
        await _dispose_client(client)
    logger.debug("MCP 客户端已全部关闭（登记表已清空）")


async def load_mcp_tools_async(settings: Settings) -> list[BaseTool]:
    """按 EXTERNAL_PROVIDER 加载 MCP 工具（异步版，供 async 上下文）。

    - mock（默认）: 返回本地 mock 工具包装，离线可用；
    - amap: 经 MultiServerMCPClient（stdio）连接 uvx amap-mcp-server；
      缺 AMAP_API_KEY → warning + 回退加载 mock 工具（README「保持 mock
      模式」契约，review P1-2）；连接失败 / 无工具 → warning + 空列表
      （外部能力降级，原生工具与其余能力不受影响，不崩溃）。
    """
    if settings.external_provider == "mock":
        return build_mock_mcp_tools()

    if not settings.amap_api_key:
        logger.warning(
            "缺少 AMAP_API_KEY：无法加载高德 MCP 工具（天气/景点/酒店），"
            "回退加载本地 mock 工具；请在 .env 配置 AMAP_API_KEY 后重启服务"
        )
        return build_mock_mcp_tools()

    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient(_amap_client_config(settings))
    register_mcp_client(client)
    try:
        tools = await client.get_tools()
    except Exception as exc:  # noqa: BLE001 - 外部 server 启动失败不崩溃，降级
        logger.warning("加载高德 MCP 工具失败，外部能力降级: %s", exc)
        await _dispose_client(client)
        _unregister_client(client)
        return []
    if not tools:
        logger.warning("高德 MCP server 未暴露任何工具，外部能力降级")
        await _dispose_client(client)
        _unregister_client(client)
    return tools


def load_mcp_tools(settings: Settings) -> list[BaseTool]:
    """按 EXTERNAL_PROVIDER 加载 MCP 工具（同步入口）。

    仅供同步上下文（同步路由/启动钩子）使用；amap 真实连接在同步上下文
    中以 asyncio.run 驱动（连接过程仅在首次请求时发生，见 spec.md 懒加载）。
    """
    if settings.external_provider == "mock":
        return build_mock_mcp_tools()
    return asyncio.run(load_mcp_tools_async(settings))
