"""POST /api/chat 契约测试（ticket 04 主缝合点：HTTP API 边界）。

TestClient + 注入假 Agent（spec.md 主缝合点替身，仿智扫通 FakeAgent 模式），
验证：请求/响应结构、history 拼接、422 校验（message 空/角色非法）、
500 统一错误结构、缺密钥时 503 可读错误。全部离线。
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from app.config import Settings
from app.main import create_app


class FakeAgent:
    """假 Agent 替身：记录收到的消息，返回固定结果或抛出预设异常。

    execute 返回 dict（模拟 AgentResult 的 JSON 可序列化形状）。
    """

    def __init__(
        self,
        answer: str = "你好，我是智旅通 TravelMate",
        trace: list[dict[str, Any]] | None = None,
        scenario: str = "qa",
        exc: Exception | None = None,
    ) -> None:
        self.answer = answer
        self.trace = trace or []
        self.scenario = scenario
        self.exc = exc
        self.received: list[BaseMessage] = []

    def execute(self, messages: list[BaseMessage]) -> dict[str, Any]:
        self.received = list(messages)
        if self.exc is not None:
            raise self.exc
        return {
            "answer": self.answer,
            "trace": self.trace,
            "scenario": self.scenario,
        }

    async def execute_async(self, messages: list[BaseMessage]) -> dict[str, Any]:
        """异步替身：API 端点经 execute_async 调用（异步执行链路）。"""
        return self.execute(messages)


def _client_with_agent(agent: FakeAgent | None = None) -> TestClient:
    app = create_app(Settings(_env_file=None))
    if agent is not None:
        app.state.agent = agent
    return TestClient(app)


class TestChatContract:
    """正常请求：响应结构与字段类型符合契约。"""

    def test_chat_returns_expected_structure(self) -> None:
        agent = FakeAgent(
            answer="签证一般需要预留 1-2 周办理。",
            trace=[{"name": "rag_summarize", "args": {"query": "签证"}, "result": "摘要"}],
            scenario="qa",
        )
        resp = _client_with_agent(agent).post(
            "/api/chat", json={"message": "签证要多久？", "history": None}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == {"answer", "trace", "scenario"}
        assert body["answer"] == "签证一般需要预留 1-2 周办理。"
        assert body["scenario"] == "qa"
        assert len(body["trace"]) == 1
        assert set(body["trace"][0]) == {"name", "args", "result"}
        assert body["trace"][0]["name"] == "rag_summarize"

    def test_chat_without_history_field_is_valid(self) -> None:
        resp = _client_with_agent(FakeAgent()).post("/api/chat", json={"message": "你好"})
        assert resp.status_code == 200

    def test_history_plus_new_message_passed_to_agent(self) -> None:
        agent = FakeAgent()
        resp = _client_with_agent(agent).post(
            "/api/chat",
            json={
                "message": "那东京呢？",
                "history": [
                    {"role": "user", "content": "去日本要签证吗？"},
                    {"role": "assistant", "content": "需要，请预留时间办理。"},
                ],
            },
        )
        assert resp.status_code == 200
        assert len(agent.received) == 3
        assert isinstance(agent.received[0], HumanMessage)
        assert agent.received[0].content == "去日本要签证吗？"
        assert isinstance(agent.received[1], AIMessage)
        assert agent.received[1].content == "需要，请预留时间办理。"
        # 新消息作为最后一条 human 消息
        assert isinstance(agent.received[-1], HumanMessage)
        assert agent.received[-1].content == "那东京呢？"

    def test_plan_scenario_field_is_passthrough(self) -> None:
        agent = FakeAgent(answer="## 智旅通行程方案", scenario="plan")
        body = _client_with_agent(agent).post(
            "/api/chat", json={"message": "规划杭州 3 日游"}
        ).json()
        assert body["scenario"] == "plan"
        assert body["answer"] == "## 智旅通行程方案"


class TestChatValidation:
    """422 校验：message 非空、role 合法（由 Pydantic 处理）。"""

    def test_empty_message_rejected(self) -> None:
        resp = _client_with_agent().post("/api/chat", json={"message": ""})
        assert resp.status_code == 422

    def test_blank_message_rejected(self) -> None:
        resp = _client_with_agent().post("/api/chat", json={"message": "   "})
        assert resp.status_code == 422

    def test_missing_message_field_rejected(self) -> None:
        resp = _client_with_agent().post("/api/chat", json={"history": []})
        assert resp.status_code == 422

    def test_invalid_history_role_rejected(self) -> None:
        resp = _client_with_agent().post(
            "/api/chat",
            json={
                "message": "你好",
                "history": [{"role": "system", "content": "hint"}],
            },
        )
        assert resp.status_code == 422


class TestChatErrors:
    """错误契约：agent 异常 → 500 统一结构；缺密钥 → 503 可读错误。"""

    def test_agent_exception_returns_unified_500(self) -> None:
        agent = FakeAgent(exc=RuntimeError("boom"))
        app = create_app(Settings(_env_file=None))
        app.state.agent = agent
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/api/chat", json={"message": "你好"})
        assert resp.status_code == 500
        body = resp.json()
        assert set(body) == {"detail"}
        assert body["detail"] == "Internal Server Error"

    def test_missing_keys_returns_readable_503(self) -> None:
        # 不注入假 agent，且无任何密钥 → 懒加载 agent 失败给出明确 503
        resp = _client_with_agent(None).post("/api/chat", json={"message": "你好"})
        assert resp.status_code == 503
        body = resp.json()
        assert set(body) == {"detail"}
        assert "DEEPSEEK_API_KEY" in body["detail"]
