"""路由模块（ticket 01）：health 路由；ticket 02 起挂载知识库路由；
ticket 04 挂载对话路由（POST /api/chat 统一入口）。

领域词汇：智旅通 TravelMate。路由通过 request.app.state.settings
读取配置，避免与配置实例耦合。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.api.chat import chat_router
from app.api.kb import kb_router
from app.config import Settings

api_router = APIRouter()
# ticket 02 契约：知识库接口路径为 /api/kb/reload；ticket 01 的 /health 保持原位
api_router.include_router(kb_router, prefix="/api")
# ticket 04 契约：统一对话入口 /api/chat（问答 + 规划双闭环）
api_router.include_router(chat_router, prefix="/api")

# 知识库状态缺省值（review P1-1，spec L41）：未执行入库时为 not_loaded
_KB_STATUS_NOT_LOADED = {"loaded": False, "docs": 0, "detail": "not_loaded"}


@api_router.get("/health")
def health(request: Request) -> dict[str, Any]:
    """健康检查：返回服务与配置摘要 + 知识库状态（review P1-1）。

    知识库状态取自 app.state.kb_status（lifespan 入库 / 缺 key 时写入）；
    未写入（应用未执行入库）时返回 not_loaded。响应绝不包含任何密钥字段。
    """
    settings: Settings = request.app.state.settings
    kb_status: dict[str, Any] = getattr(request.app.state, "kb_status", None)
    if kb_status is None:
        kb_status = _KB_STATUS_NOT_LOADED
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.app_version,
        "provider": settings.external_provider,
        "kb": kb_status,
    }
