"""Agent 双闭环契约测试（ticket 04 次缝合点：Agent 执行边界）。

注入脚本化假 LLM（ScriptedChatModel）返回固定工具调用序列，离线验证：
- 问答场景：tool_call rag_summarize → 最终文本，trace 含 rag_summarize，scenario=qa；
- 规划场景：fill_context_for_plan + 天气/景点/酒店/预算工具链 → 最终文本，
  fill_context_for_plan 触发动态提示词切换到规划提示词（假 LLM 记录每次
  收到的 system 提示词，断言切换后的提示词含行程方案关键词），trace 含全部
  工具，scenario=plan；
- 参数不全：假 LLM 返回纯文本追问 → answer 即追问文本；
- 工具层：estimate_budget 明细文本 / rag_summarize 缺服务明确报错 /
  fill_context_for_plan 场景开关 / mock MCP 工具离线可用 / amap 缺 key 降级。

全部离线：无密钥、无外网；知识库用 kb_workspace + HashEmbeddings；
提示词使用真实文件（提示词本身就是契约的一部分）。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from app.agents import tools as tools_module
from app.agents.middleware import build_middleware
from app.agents.tools import (
    ToolUnavailableError,
    build_mock_mcp_tools,
    build_native_tools,
    load_mcp_tools,
)
from app.agents.travel_agent import create_agent
from app.config import Settings
from app.services.rag_service import RagService


class ScriptedChatModel(BaseChatModel):
    """脚本化假 LLM：按预设序列依次返回 AIMessage，并记录收到的 system 提示词。

    - responses: 预设响应序列（工具调用消息 + 最终文本）；
    - 序列耗尽后重复最后一条（保证 agent 循环必然终止）；
    - bind_tools 返回自身（create_agent 绑定工具时不改变行为）。
    """

    responses: list[AIMessage] = Field(default_factory=list)
    system_prompts: list[str] = Field(default_factory=list)
    _index: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted-chat-model"

    def bind_tools(self, tools: list, **kwargs: Any) -> "ScriptedChatModel":
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        for msg in messages:
            if getattr(msg, "type", "") == "system" and msg.content:
                self.system_prompts.append(str(msg.content))
        response = self.responses[min(self._index, len(self.responses) - 1)]
        self._index += 1
        return ChatResult(generations=[ChatGeneration(message=response)])


def _tool_call_message(*calls: tuple[str, dict]) -> AIMessage:
    """构造带多个工具调用的 AIMessage（id 从 call_0 递增）。"""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"call_{i}", "type": "tool_call"}
            for i, (name, args) in enumerate(calls)
        ],
    )


def _prompts_dir():
    """真实提示词目录（qa_prompt.txt / plan_prompt.txt 是本 ticket 交付物）。"""
    return Settings(_env_file=None).prompts_dir


class TestQaScenario:
    """问答场景：rag_summarize 工具链 → 最终文本，scenario=qa。"""

    def test_rag_summarize_tool_is_invoked_and_scenario_is_qa(
        self, kb_workspace, hash_embeddings, fake_chat_model
    ) -> None:
        kb_workspace.write_doc(
            "签证办理指南.md",
            "前往部分国家需要提前办理签证，请预留 1-2 周办理时间。",
        )
        store = kb_workspace.create_store(hash_embeddings)
        store.ingest_directory()
        rag = RagService(vector_store=store, chat_model=fake_chat_model)

        final_answer = "去日本需要提前办理签证，建议预留 1-2 周办理时间。"
        model = ScriptedChatModel(
            responses=[
                _tool_call_message(("rag_summarize", {"query": "去日本需要签证吗？"})),
                AIMessage(content=final_answer),
            ]
        )
        agent = create_agent(
            model=model,
            tools=build_native_tools(rag),
            middleware=build_middleware(_prompts_dir()),
        )

        result = asyncio.run(
            agent.execute_async([HumanMessage(content="去日本需要签证吗？")])
        )

        assert result.answer == final_answer
        assert [t["name"] for t in result.trace] == ["rag_summarize"]
        assert result.trace[0]["args"] == {"query": "去日本需要签证吗？"}
        assert result.trace[0]["result"]  # 结果摘要非空
        assert result.scenario == "qa"
        # 首轮 system 提示词是问答提示词（旅行知识客服/攻略定位）
        assert model.system_prompts and "旅行知识" in model.system_prompts[0]


class TestPlanScenario:
    """规划场景：完整工具链 + 提示词切换，scenario=plan。"""

    def test_full_tool_chain_and_prompt_switch(self) -> None:
        settings = Settings(_env_file=None)
        plan_answer = (
            "# 智旅通行程方案\n\n## 第 1 天\n- 西湖（免费）\n\n"
            "## 预算明细\n| 分项 | 金额 |\n|---|---|\n| 合计 | 2000 元 |"
        )
        model = ScriptedChatModel(
            responses=[
                _tool_call_message(
                    ("fill_context_for_plan", {}),
                    ("get_weather", {"city": "杭州"}),
                    ("search_attractions", {"city": "杭州"}),
                    ("recommend_hotels", {"city": "杭州", "nightly_budget": 300.0}),
                    (
                        "estimate_budget",
                        {"city": "杭州", "days": 3, "budget": 2000.0, "travelers": 2},
                    ),
                ),
                AIMessage(content=plan_answer),
            ]
        )
        agent = create_agent(
            model=model,
            tools=build_native_tools(None) + build_mock_mcp_tools(),
            middleware=build_middleware(settings.prompts_dir),
        )

        result = asyncio.run(
            agent.execute_async(
                [HumanMessage(content="请帮我规划杭州 3 日游，预算 2000 元，2 人，每晚住宿上限 300 元")],
            )
        )

        assert result.scenario == "plan"
        assert [t["name"] for t in result.trace] == [
            "fill_context_for_plan",
            "get_weather",
            "search_attractions",
            "recommend_hotels",
            "estimate_budget",
        ]
        assert result.answer == plan_answer
        # 提示词切换：首轮为问答提示词；fill_context_for_plan 触发后为规划提示词
        assert len(model.system_prompts) >= 2
        assert "旅行知识" in model.system_prompts[0]
        assert "智旅通行程方案" in model.system_prompts[1]
        assert model.system_prompts[1] != model.system_prompts[0]


class TestInsufficientParams:
    """参数不全：模型直接反问，answer 即追问文本（不硬编方案）。"""

    def test_pure_text_follow_up_passes_through(self) -> None:
        follow_up = "请问您想规划哪个城市的行程？需要几天、预算多少、几人出行呢？"
        model = ScriptedChatModel(responses=[AIMessage(content=follow_up)])
        agent = create_agent(
            model=model,
            tools=build_native_tools(None) + build_mock_mcp_tools(),
            middleware=build_middleware(_prompts_dir()),
        )

        result = asyncio.run(agent.execute_async([HumanMessage(content="帮我规划行程")]))

        assert result.answer == follow_up
        assert result.trace == []
        assert result.scenario == "qa"


class TestMiddlewareAssembly:
    """中间件装配：三个中间件就位（monitor_tool / log_before_model / scenario_prompt_switch）。"""

    def test_build_middleware_returns_three_named_middleware(self) -> None:
        middleware = build_middleware(_prompts_dir())
        names = {m.name for m in middleware}
        assert names == {"monitor_tool", "log_before_model", "scenario_prompt_switch"}


class TestNativeTools:
    """原生工具契约：rag_summarize / estimate_budget / fill_context_for_plan。"""

    def test_estimate_budget_returns_breakdown_text(self) -> None:
        tools = {t.name: t for t in build_native_tools(None)}
        out = tools["estimate_budget"].invoke(
            {"city": "杭州", "days": 2, "budget": 2000.0, "travelers": 1}
        )
        for marker in ("门票", "交通", "住宿", "餐饮", "合计"):
            assert marker in out, f"预算明细缺少 {marker}"

    def test_estimate_budget_invalid_args_return_readable_text(self) -> None:
        tools = {t.name: t for t in build_native_tools(None)}
        out = tools["estimate_budget"].invoke({"city": "", "days": 2})
        assert "失败" in out  # 业务异常转可读文本，不向模型抛错

    def test_rag_summarize_raises_when_service_unavailable(self) -> None:
        tools = {t.name: t for t in build_native_tools(None)}
        with pytest.raises(ToolUnavailableError, match="知识库"):
            tools["rag_summarize"].invoke({"query": "杭州有什么好玩的？"})

    def test_fill_context_for_plan_is_scene_switch(self) -> None:
        tools = {t.name: t for t in build_native_tools(None)}
        out = tools["fill_context_for_plan"].invoke({})
        assert out  # 返回非空场景标记文本（无业务逻辑）


def test_relative_config_is_independent_of_launch_directory(monkeypatch, tmp_path):
    from app.config import PROJECT_ROOT
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PROMPTS_DIR", "data/prompts")
    assert Settings(_env_file=None).prompts_dir == PROJECT_ROOT / "data/prompts"


@pytest.mark.parametrize(("name", "payload", "expected"), [
    ("maps_weather", {"city": "杭州市", "forecasts": [
        {"date": "2026-01-01", "dayweather": "晴", "nightweather": "阴"}
    ]}, "杭州市 · 1 天预报 · 2026-01-01 白天晴，夜间阴"),
    ("maps_text_search", {"pois": [{"name": "甲"}, {"name": "乙"}]}, "返回 2 个地点 · 甲、乙"),
    ("maps_text_search", {"pois": []}, "未找到匹配地点"),
    ("maps_weather", {"error": "upstream error details"}, "高德查询失败或返回格式异常"),
])
def test_amap_trace_summary(name, payload, expected):
    import json
    from langchain_core.messages import ToolMessage
    from app.agents.travel_agent import extract_trace

    content = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
    request = AIMessage(content="", tool_calls=[{"id": "t1", "name": name, "args": {}}])
    result = ToolMessage(content=content, tool_call_id="t1")
    assert extract_trace([request, result])[0]["result"] == expected
    assert result.content == content


class TestMcpTools:
    """MCP 工具加载（ADR-0002 双模式）：mock 离线可用；amap 缺 key 降级。"""

    def test_mock_mcp_tools_offline_three_tools(self) -> None:
        tools = {t.name: t for t in build_mock_mcp_tools()}
        assert set(tools) == {"get_weather", "search_attractions", "recommend_hotels"}
        assert "【天气】杭州" in tools["get_weather"].invoke({"city": "杭州"})

    def test_no_hotel_limit_from_trip_total(self) -> None:
        hotel = {t.name: t for t in build_mock_mcp_tools()}["recommend_hotels"]
        assert "预算提示" not in hotel.invoke({"city": "杭州"})
        assert "按每晚 300 元筛选" in hotel.invoke({"city": "杭州", "nightly_budget": 300})

    @pytest.mark.parametrize("invalid", [{"budget": 2000}, {"nightly_budget": -1},
                                         {"nightly_budget": float("inf")}, {"city": " "}])
    def test_invalid_hotel_arguments(self, invalid: dict) -> None:
        from pydantic import ValidationError

        hotel = {t.name: t for t in build_mock_mcp_tools()}["recommend_hotels"]
        with pytest.raises(ValidationError):
            hotel.invoke({"city": "杭州", **invalid})

    def test_load_mcp_tools_mock_default_returns_three(self) -> None:
        tools = load_mcp_tools(Settings(_env_file=None))
        assert {t.name for t in tools} == {
            "get_weather",
            "search_attractions",
            "recommend_hotels",
        }

    def test_load_mcp_tools_amap_missing_key_warns_and_falls_back_to_mock(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        # review P1-2：amap 缺 key 打 warning 并回退加载 mock 工具（README 契约
        # 「未配置 AMAP_API_KEY 时保持 mock 模式」），而非返回空工具列表
        settings = Settings(_env_file=None, external_provider="amap")
        with caplog.at_level(logging.WARNING, logger="travelmate"):
            tools = load_mcp_tools(settings)
        assert {t.name for t in tools} == {
            "get_weather",
            "search_attractions",
            "recommend_hotels",
        }
        assert "AMAP_API_KEY" in "\n".join(caplog.messages)


class TestMcpClientLifecycle:
    """MCP 客户端生命周期（review P0-2）：创建登记、失败立即释放、关闭钩子统一释放。

    langchain-mcp-adapters 0.1.x 移除了 MultiServerMCPClient 的 async with /
    aclose 支持（见其 ASYNC_CONTEXT_MANAGER_ERROR），故关闭路径统一收敛到
    tools 模块的注册表：amap 客户端创建后登记，应用关闭（lifespan 退出）时经
    close_mcp_clients() 逐个释放；加载失败路径立即释放并摘除登记。
    """

    @pytest.fixture(autouse=True)
    def _drain_registry(self) -> Any:
        """每个用例前后清空客户端注册表，避免用例间残留干扰断言。"""
        asyncio.run(tools_module.close_mcp_clients())
        yield
        asyncio.run(tools_module.close_mcp_clients())

    def test_close_mcp_clients_closes_registered_clients(self) -> None:
        closed: list[str] = []

        class FakeClient:
            def __init__(self, name: str) -> None:
                self.name = name

            async def aclose(self) -> None:
                closed.append(self.name)

        tools_module.register_mcp_client(FakeClient("amap"))
        tools_module.register_mcp_client(FakeClient("weather"))
        asyncio.run(tools_module.close_mcp_clients())
        assert closed == ["weather", "amap"]  # 逐个关闭（后登记先关）
        assert tools_module._MCP_CLIENTS == []  # 关闭后登记表清空（幂等）

    def test_close_mcp_clients_is_idempotent(self) -> None:
        # 空注册表调用不抛错；重复调用不重复关闭
        asyncio.run(tools_module.close_mcp_clients())
        assert tools_module._MCP_CLIENTS == []

    def test_load_mcp_tools_amap_connection_failure_disposes_client(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 连接失败（如 uvx 不可用）：warning + 返回空列表，且已创建客户端
        # 立即释放并摘除登记，不残留（子进程泄漏修复路径）
        created: list[Any] = []

        class FakeClient:
            def __init__(self, config: dict) -> None:
                self.closed = False
                created.append(self)

            async def get_tools(self) -> list:
                raise RuntimeError("uvx 不可用")

            async def aclose(self) -> None:
                self.closed = True

        monkeypatch.setattr(
            "langchain_mcp_adapters.client.MultiServerMCPClient", FakeClient
        )
        settings = Settings(
            _env_file=None, external_provider="amap", amap_api_key="sk-amap-test"
        )
        tools = load_mcp_tools(settings)
        assert tools == []
        assert len(created) == 1
        assert created[0].closed is True  # 失败路径已释放
        assert tools_module._MCP_CLIENTS == []  # 未残留登记
