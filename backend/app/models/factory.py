"""模型工厂（ticket 04 交付物，ADR-0003 双提供商选型）。

实现自 ticket 02 的 services/model_factory.py 迁移而来（该路径保留为
兼容层重导出，既有导入不破坏）；模型实例一律经工厂 + 配置创建，
换模型只改 .env / 配置，不改代码。

- 聊天模型：langchain_deepseek.ChatDeepSeek，model = settings.chat_model_name
  （走 DEEPSEEK_API_KEY）；
- 嵌入模型：DashScope text-embedding-v4（走 DASHSCOPE_API_KEY）。
  已知偏差（ticket 02 记录）：langchain_dashscope 0.1.8 的 __init__.py
  仍引用 langchain_core.pydantic_v1（langchain-core 1.x 已移除该兼容层），
  包整体无法导入；故嵌入模型从 langchain_community.embeddings.dashscope
  导入 DashScopeEmbeddings（同一类，社区维护路径）。

设计要点：
- 懒加载/按需构建：工厂函数在调用时构建实例，应用启动阶段不创建模型；
- 缺密钥不在此处崩溃：密钥为 Optional，工厂抛 MissingApiKeyError
  （明确领域错误），由调用方（启动钩子 / API 路由）决定降级策略。
"""

from __future__ import annotations

from langchain_community.embeddings.dashscope import DashScopeEmbeddings
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_deepseek import ChatDeepSeek

from app.config import Settings


class MissingApiKeyError(RuntimeError):
    """使用模型所需密钥缺失时抛出的明确错误。

    与应用启动解耦：密钥为 Optional，应用照常启动，仅在真正创建模型
    使用对应能力时才报错（ticket 01 关键设计）。
    """


def create_chat_model(settings: Settings) -> BaseChatModel:
    """按配置创建聊天模型（DeepSeek deepseek-v4-flash，ADR-0003）。

    抛出:
        MissingApiKeyError: DEEPSEEK_API_KEY 缺失时。
    """
    if not settings.deepseek_api_key:
        raise MissingApiKeyError(
            "缺少 DEEPSEEK_API_KEY：无法创建聊天模型"
            f" {settings.chat_model_name}，请在 .env 中配置后重启服务"
        )
    return ChatDeepSeek(model=settings.chat_model_name, api_key=settings.deepseek_api_key)


def create_embedding_model(settings: Settings) -> Embeddings:
    """按配置创建嵌入模型（DashScope text-embedding-v4，ADR-0003）。

    抛出:
        MissingApiKeyError: DASHSCOPE_API_KEY 缺失时。
    """
    if not settings.dashscope_api_key:
        raise MissingApiKeyError(
            "缺少 DASHSCOPE_API_KEY：无法创建嵌入模型"
            f" {settings.embedding_model_name}，请在 .env 中配置后重启服务"
        )
    return DashScopeEmbeddings(
        model=settings.embedding_model_name,
        dashscope_api_key=settings.dashscope_api_key,
    )


# ticket 04 命名别名：chat_model / embedding_model 与 create_* 同一工厂函数
chat_model = create_chat_model
"""聊天模型工厂别名（ticket 04 契约命名）。"""

embedding_model = create_embedding_model
"""嵌入模型工厂别名（ticket 04 契约命名）。"""

__all__ = [
    "MissingApiKeyError",
    "chat_model",
    "create_chat_model",
    "create_embedding_model",
    "embedding_model",
]
