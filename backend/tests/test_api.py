"""API 边界契约测试（ticket 01 缝合点之二 + review 修复）。

期望值来自 ticket 01 / spec.md 字面量；用 TestClient 验证 HTTP 边界，
不测实现细节。全部离线，不依赖密钥与外网；配置构造显式 _env_file=None
（hermetic，防开发机 .env 污染）。
"""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app as module_level_app
from app.main import (
    create_app,
    ingest_knowledge_base_on_startup,
    warn_missing_keys,
)


class TestHealth:
    """GET /health 契约：ticket 01 规定返回
    {status, app, version, provider}；review P1-1（spec L41）追加知识库状态
    kb: {loaded, docs, detail}。不得包含任何密钥。"""

    def test_health_returns_expected_structure(self) -> None:
        client = TestClient(create_app(Settings(_env_file=None)))
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {
            "status": "ok",
            "app": "智旅通 TravelMate",
            "version": "0.1.0",
            "provider": "mock",
            "kb": {"loaded": False, "docs": 0, "detail": "not_loaded"},
        }

    def test_health_never_exposes_secrets(self) -> None:
        client = TestClient(create_app(Settings(_env_file=None)))
        body = client.get("/health").json()
        # 响应字段集合即契约：不允许出现任何密钥字段
        assert set(body) == {"status", "app", "version", "provider", "kb"}
        # kb 子结构同样只含契约字段，不含密钥
        assert set(body["kb"]) == {"loaded", "docs", "detail"}

    def test_health_reflects_env_provider(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("EXTERNAL_PROVIDER", "amap")
        client = TestClient(create_app(Settings(_env_file=None)))
        body = client.get("/health").json()
        assert body["provider"] == "amap"


class TestHealthKbStatus:
    """GET /health 的 kb 状态字段（review P1-1，spec L41 契约）。

    - 未执行入库（TestClient 未进入 lifespan）→ detail=not_loaded；
    - 启动入库缺嵌入密钥 → detail=missing_key；
    - 启动入库成功 → detail=ingested，loaded=True，docs=向量分片数。
    """

    def test_kb_defaults_to_not_loaded(self) -> None:
        client = TestClient(create_app(Settings(_env_file=None)))
        assert client.get("/health").json()["kb"] == {
            "loaded": False,
            "docs": 0,
            "detail": "not_loaded",
        }

    def test_kb_missing_key_after_startup_ingest(self) -> None:
        app = create_app(Settings(_env_file=None))
        ingest_knowledge_base_on_startup(app, Settings(_env_file=None))
        client = TestClient(app)
        assert client.get("/health").json()["kb"] == {
            "loaded": False,
            "docs": 0,
            "detail": "missing_key",
        }

    def test_kb_ingested_after_startup_ingest(
        self, kb_workspace, hash_embeddings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        kb_workspace.write_doc(
            "旅行安全与健康.md", "出发前购买旅行保险，证件复印件与原件分开放置。"
        )
        # 注入假嵌入：VectorStoreService 引用 vector_store 模块级导入的工厂
        monkeypatch.setattr(
            "app.services.vector_store.create_embedding_model",
            lambda settings: hash_embeddings,
        )
        app = create_app(kb_workspace.settings())
        ingest_knowledge_base_on_startup(app, kb_workspace.settings())
        kb = app.state.kb_status
        assert kb["detail"] == "ingested"
        assert kb["loaded"] is True
        assert kb["docs"] >= 1
        # 清理：关闭入库创建的 Chroma 连接，便于 kb_workspace 删除目录
        app.state.vector_store.close()


class TestLifespanShutdown:
    """应用关闭钩子（review P0-2）：lifespan 退出时关闭已登记的 MCP 客户端。"""

    def test_shutdown_closes_registered_mcp_clients(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.agents import tools as tools_module
        from app.logging_conf import logger as travelmate_logger

        # 不真正配置日志（setup_logging 会清掉 travelmate logger 上的
        # caplog handler 并关闭 propagate，影响同会话后续 caplog 用例）
        monkeypatch.setattr("app.main.setup_logging", lambda *a, **k: travelmate_logger)

        closed: list[str] = []

        class FakeClient:
            async def aclose(self) -> None:
                closed.append("closed")

        tools_module.register_mcp_client(FakeClient())

        app = create_app(Settings(_env_file=None))
        with TestClient(app):
            pass  # 启动（入库缺 key 跳过）→ 退出触发 lifespan 关闭钩子

        assert closed == ["closed"]
        assert tools_module._MCP_CLIENTS == []


class TestErrorContract:
    """统一错误结构契约：{detail: ...} + 合适的 HTTP 状态码。"""

    def test_unknown_route_returns_404_detail(self) -> None:
        client = TestClient(create_app(Settings(_env_file=None)))
        resp = client.get("/no-such-route")
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Not Found"}

    def test_unhandled_exception_returns_unified_500(self) -> None:
        app = create_app(Settings(_env_file=None))

        @app.get("/boom")
        def boom() -> None:  # pragma: no cover - 仅用于触发异常处理器
            raise RuntimeError("boom")

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/boom")
        assert resp.status_code == 500
        body = resp.json()
        assert set(body) == {"detail"}
        assert isinstance(body["detail"], str)
        assert body["detail"]


class TestUvicornEntry:
    """uvicorn app.main:app 引用的模块级实例契约。"""

    def test_module_level_app_is_fastapi_instance(self) -> None:
        assert isinstance(module_level_app, FastAPI)
        assert module_level_app.title == "智旅通 TravelMate"


class TestMissingKeyWarnings:
    """缺密钥启动提示契约（review 修复）：缺失时明确告警而非静默。

    直接测 warn_missing_keys（不经过 lifespan，避免 setup_logging
    清掉 caplog 挂在 travelmate logger 上的 handler）。
    """

    def test_missing_keys_log_warnings(self, caplog: pytest.LogCaptureFixture) -> None:
        settings = Settings(_env_file=None)
        with caplog.at_level(logging.WARNING, logger="travelmate"):
            warn_missing_keys(settings)
        messages = "\n".join(caplog.messages)
        assert "DEEPSEEK_API_KEY" in messages
        assert "DASHSCOPE_API_KEY" in messages
        # mock 模式下高德密钥非必需，不应告警
        assert "AMAP_API_KEY" not in messages

    def test_amap_mode_warns_missing_amap_key(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        settings = Settings(_env_file=None, external_provider="amap")
        with caplog.at_level(logging.WARNING, logger="travelmate"):
            warn_missing_keys(settings)
        assert "AMAP_API_KEY" in "\n".join(caplog.messages)

    def test_no_warning_when_keys_present(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-x")
        monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-y")
        settings = Settings(_env_file=None)
        with caplog.at_level(logging.WARNING, logger="travelmate"):
            warn_missing_keys(settings)
        assert caplog.messages == []


class TestKbReloadApi:
    """POST /api/kb/reload 契约（ticket 02）。

    假 embedding + 隔离的临时 persist 目录（kb_workspace），
    全离线验证：首次入库 → 再次重载跳过（MD5 去重）→ 响应结构。
    """

    def test_reload_returns_per_file_results_and_counts(
        self, kb_workspace, hash_embeddings
    ) -> None:
        from app.main import create_app

        kb_workspace.write_doc(
            "旅行安全与健康.md", "出发前购买旅行保险，证件复印件与原件分开放置。"
        )
        app = create_app(kb_workspace.settings())
        app.state.vector_store = kb_workspace.create_store(hash_embeddings)
        client = TestClient(app)

        resp = client.post("/api/kb/reload")
        assert resp.status_code == 200
        body = resp.json()
        assert body["collection"] == "travelmate_test"
        assert body["counts"] == {"loaded": 1, "skipped": 0, "failed": 0}
        assert len(body["files"]) == 1
        file_result = body["files"][0]
        assert file_result["status"] == "loaded"
        assert file_result["chunks"] >= 1
        assert file_result["path"] == "旅行安全与健康.md"

        # 再次重载：MD5 去重 → 全部跳过，向量数不增长
        resp2 = client.post("/api/kb/reload")
        body2 = resp2.json()
        assert body2["counts"] == {"loaded": 0, "skipped": 1, "failed": 0}

    def test_reload_without_key_returns_clear_error(self, kb_workspace) -> None:
        from app.main import create_app

        # 不注入 vector_store，且配置无 DASHSCOPE key → 明确的 503 错误而非崩溃
        app = create_app(kb_workspace.settings())
        client = TestClient(app)
        resp = client.post("/api/kb/reload")
        assert resp.status_code == 503
        body = resp.json()
        assert set(body) == {"detail"}
        assert "DASHSCOPE_API_KEY" in body["detail"]
