"""配置层契约测试（ticket 01 缝合点之一 + review 修复）。

期望值全部来自独立来源（ticket / spec / CONTEXT.md 的字面量），
不与实现互相印证；不测实现细节。

Hermetic 约定（review 修复）：所有 Settings 构造显式传 `_env_file=None`，
避免读到开发机真实 .env 而污染断言——测试必须可在任何机器复现。
"""

import pytest
from pydantic import ValidationError

from app.config import Settings


def make_settings(**overrides) -> Settings:
    """构造不读 .env 的测试配置：环境变量仍可生效（monkeypatch）。"""
    return Settings(_env_file=None, **overrides)


class TestDefaultValues:
    """默认值契约：来源为 ticket 01 与 spec.md 的字面量。"""

    def test_identity_defaults(self) -> None:
        settings = make_settings()
        # 产品名与版本：CONTEXT.md / ticket 01
        assert settings.app_name == "智旅通 TravelMate"
        assert settings.app_version == "0.1.0"

    def test_model_defaults(self) -> None:
        settings = make_settings()
        # 模型默认值：spec.md Implementation Decisions / ADR-0003
        assert settings.chat_model_name == "deepseek-v4-flash"
        assert settings.embedding_model_name == "text-embedding-v4"

    def test_provider_defaults_to_mock(self) -> None:
        settings = make_settings()
        # 外部能力默认 mock：spec.md / ADR-0002
        assert settings.external_provider == "mock"

    def test_retrieval_defaults(self) -> None:
        settings = make_settings()
        # 检索 top-k=3：spec.md Implementation Decisions
        assert settings.retrieval_k == 3

    def test_collection_default(self) -> None:
        settings = make_settings()
        assert settings.collection_name == "travelmate_kb"

    def test_server_defaults(self) -> None:
        settings = make_settings()
        assert settings.host == "0.0.0.0"
        assert settings.port == 8000
        assert settings.log_level == "INFO"

    def test_data_dir_under_backend(self) -> None:
        settings = make_settings()
        # ticket 01 字面量：data_dir 默认 backend/data
        assert settings.data_dir.name == "data"
        assert settings.data_dir.parent.name == "backend"

    def test_knowledge_dir_under_data(self) -> None:
        settings = make_settings()
        # spec.md：知识库位于 data/knowledge/
        assert settings.knowledge_dir.name == "knowledge"
        assert settings.knowledge_dir.parent.name == "data"

    def test_log_dir_under_backend(self) -> None:
        settings = make_settings()
        # ticket 01：统一日志输出到 backend 下的 logs/
        assert settings.log_dir.name == "logs"
        assert settings.log_dir.parent.name == "backend"

    def test_frontend_dir_default(self) -> None:
        settings = make_settings()
        # ticket 01：独立前端目录 frontend/
        assert settings.frontend_dir.name == "frontend"

    def test_prompts_dir_default(self) -> None:
        settings = make_settings()
        # spec.md：提示词目录（qa/plan/rag_summarize 三套中文提示词）
        assert settings.prompts_dir.name == "prompts"


class TestEnvOverride:
    """环境变量覆盖契约：pydantic-settings 默认行为。"""

    def test_env_vars_override_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("APP_NAME", "测试实例")
        monkeypatch.setenv("CHAT_MODEL_NAME", "my-chat-model")
        monkeypatch.setenv("EMBEDDING_MODEL_NAME", "my-embed-model")
        monkeypatch.setenv("EXTERNAL_PROVIDER", "amap")
        monkeypatch.setenv("RETRIEVAL_K", "7")
        monkeypatch.setenv("LOG_LEVEL", "DEBUG")
        monkeypatch.setenv("PORT", "9000")
        settings = make_settings()
        assert settings.app_name == "测试实例"
        assert settings.chat_model_name == "my-chat-model"
        assert settings.embedding_model_name == "my-embed-model"
        assert settings.external_provider == "amap"
        assert settings.retrieval_k == 7
        assert settings.log_level == "DEBUG"
        assert settings.port == 9000

    def test_api_key_read_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-placeholder")
        settings = make_settings()
        assert settings.deepseek_api_key == "sk-test-placeholder"


class TestProviderValidation:
    """external_provider 取值校验：仅允许 mock | amap（spec / ADR-0002）。"""

    def test_invalid_provider_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EXTERNAL_PROVIDER", "baidu")
        with pytest.raises(ValidationError):
            Settings()


class TestNoKeysStartup:
    """缺密钥可启动（ticket 01 关键设计）：密钥为 Optional，缺失时应用不崩溃。"""

    def test_missing_api_keys_default_to_none(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY", "AMAP_API_KEY"):
            monkeypatch.delenv(name, raising=False)
        settings = make_settings()
        assert settings.deepseek_api_key is None
        assert settings.dashscope_api_key is None
        assert settings.amap_api_key is None


class TestKnowledgeIngestDefaults:
    """ticket 02 新增配置字段默认值：切分参数与向量库/清单路径。"""

    def test_chunk_defaults(self) -> None:
        settings = make_settings()
        # spec.md：chunk 200 / overlap 20（沿用智扫通已验证参数）
        assert settings.chunk_size == 200
        assert settings.chunk_overlap == 20

    def test_chunk_size_must_be_positive(self) -> None:
        with pytest.raises(ValidationError):
            make_settings(chunk_size=0)

    def test_vectorstore_dir_under_backend_data(self) -> None:
        settings = make_settings()
        # ticket 02：persist 目录默认 backend/data/vectorstore（已 gitignore）
        assert settings.vectorstore_dir.name == "vectorstore"
        assert settings.vectorstore_dir.parent.name == "data"

    def test_knowledge_md5_file_under_backend_data(self) -> None:
        settings = make_settings()
        # ticket 02：MD5 清单默认 backend/data/knowledge_md5.txt
        assert settings.knowledge_md5_file.name == "knowledge_md5.txt"
        assert settings.knowledge_md5_file.parent.name == "data"
