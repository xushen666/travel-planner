"""知识库路由（ticket 02）：POST /api/kb/reload 手动重载。

挂载到现有 api_router（app/api/__init__.py 中 include_router），
路由经 request.app.state 读取配置与已建服务实例，避免与配置耦合。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.config import Settings
from app.services.model_factory import MissingApiKeyError
from app.services.vector_store import VectorStoreService

kb_router = APIRouter(prefix="/kb", tags=["knowledge-base"])


@kb_router.post("/reload")
def reload_knowledge_base(request: Request) -> dict[str, Any]:
    """扫描 knowledge_dir 入库（MD5 去重），返回每文件处理结果与计数。

    应用启动时（lifespan）已入库的服务实例挂在 app.state.vector_store；
    若尚未创建（例如缺嵌入密钥启动被跳过），此处按配置即时创建，
    缺 DASHSCOPE_API_KEY 时返回明确的 503 错误而非静默失败。
    重载成功后同步 app.state.kb_status（review P1-1：/health 的 kb 状态
    反映最新入库结果，避免启动后手动重载导致状态过期）。
    """
    settings: Settings = request.app.state.settings
    store: VectorStoreService | None = getattr(request.app.state, "vector_store", None)
    if store is None:
        try:
            store = VectorStoreService(settings)
        except MissingApiKeyError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        request.app.state.vector_store = store
    result = store.ingest_directory()
    request.app.state.kb_status = {
        "loaded": True,
        "docs": store.count(),
        "detail": "ingested",
    }
    return result
