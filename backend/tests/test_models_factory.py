"""模型工厂契约测试（ticket 04：app/models/factory.py，ADR-0003 双提供商选型）。

- 聊天模型：ChatDeepSeek，model = settings.chat_model_name（走 DEEPSEEK_API_KEY）；
- 嵌入模型：DashScopeEmbeddings，model = settings.embedding_model_name
  （langchain_community 路径，见 ticket 02 Answer：langchain-dashscope 0.1.8
  与 langchain-core 1.x 不兼容）；
- 缺密钥抛 MissingApiKeyError（工厂不崩溃，调用方按需处理）；
- chat_model / embedding_model 为 ticket 04 别名（同工厂函数）。

全部离线：构造模型实例不发起网络请求。
"""

from __future__ import annotations

import pytest
from langchain_community.embeddings.dashscope import DashScopeEmbeddings
from langchain_deepseek import ChatDeepSeek

from app.config import Settings
from app.models.factory import (
    MissingApiKeyError,
    chat_model,
    create_chat_model,
    create_embedding_model,
    embedding_model,
)


class TestChatModelFactory:
    """聊天模型工厂：ChatDeepSeek + 配置模型名。"""

    def test_create_chat_model_builds_chatdeepseek(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
        settings = Settings(_env_file=None)
        model = create_chat_model(settings)
        assert isinstance(model, ChatDeepSeek)
        assert model.model_name == settings.chat_model_name

    def test_chat_model_alias_uses_same_factory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
        settings = Settings(_env_file=None)
        assert chat_model(settings).model_name == settings.chat_model_name

    def test_missing_key_raises_clear_error(self) -> None:
        with pytest.raises(MissingApiKeyError, match="DEEPSEEK_API_KEY"):
            create_chat_model(Settings(_env_file=None))


class TestEmbeddingModelFactory:
    """嵌入模型工厂：DashScopeEmbeddings + 配置模型名。"""

    def test_create_embedding_model_builds_dashscope(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-y")
        settings = Settings(_env_file=None)
        model = create_embedding_model(settings)
        assert isinstance(model, DashScopeEmbeddings)
        assert model.model == settings.embedding_model_name

    def test_embedding_model_alias_uses_same_factory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-y")
        settings = Settings(_env_file=None)
        assert embedding_model(settings).model == settings.embedding_model_name

    def test_missing_key_raises_clear_error(self) -> None:
        with pytest.raises(MissingApiKeyError, match="DASHSCOPE_API_KEY"):
            create_embedding_model(Settings(_env_file=None))
