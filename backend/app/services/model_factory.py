"""模型工厂兼容层（ticket 02 路径，保留既有导入不破坏）。

实现已迁移至 `app/models/factory.py`（ticket 04 交付物路径）；
本模块仅重导出，`from app.services.model_factory import ...` 的既有
调用（vector_store / rag_service / api/kb / main / 测试）不受影响。
"""

from __future__ import annotations

from app.models.factory import (  # noqa: F401 - 兼容层重导出
    MissingApiKeyError,
    create_chat_model,
    create_embedding_model,
)

__all__ = ["MissingApiKeyError", "create_chat_model", "create_embedding_model"]
