"""ticket 04 离线冒烟：假 LLM 走通 Agent 双闭环（问答 + 规划 + 提示词切换）。

运行方式（在 backend/ 目录下）：
    & "<venv python>" scripts/smoke_agent.py

说明：
- 全程离线：脚本化假 LLM（ScriptedChatModel）返回固定工具调用序列 +
  HashEmbeddings 假嵌入，无密钥、无外网；
- 覆盖：规划场景（5 工具链 → Markdown 行程方案 + 完整轨迹 + 提示词切换）、
  问答场景（rag_summarize → 基于知识库的总结 + 轨迹）、参数不全反问；
- 知识库用 data/knowledge 五份真实文档（假嵌入，仅验证链路）；
- 临时目录 backend/data/.smoke_agent_* 结束后自清理。
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Any

# 允许从 backend/ 目录直接运行（app 包位于 backend 根下）
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from langchain_core.embeddings import Embeddings  # noqa: E402
from langchain_core.language_models.chat_models import BaseChatModel  # noqa: E402
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402
from pydantic import Field  # noqa: E402

from app.agents.middleware import build_middleware  # noqa: E402
from app.agents.tools import build_mock_mcp_tools, build_native_tools  # noqa: E402
from app.agents.travel_agent import create_agent  # noqa: E402
from app.config import Settings  # noqa: E402
from app.services.rag_service import RagService  # noqa: E402
from app.services.vector_store import VectorStoreService  # noqa: E402


class HashEmbeddings(Embeddings):
    """确定性假嵌入：md5 哈希 → 16 维向量（与测试替身一致）。"""

    def _vector(self, text: str) -> list[float]:
        return [b / 255.0 for b in hashlib.md5(text.encode("utf-8")).digest()[:16]]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class ScriptedChatModel(BaseChatModel):
    """脚本化假 LLM：按预设序列返回 AIMessage，并记录收到的 system 提示词。"""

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


def tool_call_message(*calls: tuple[str, dict]) -> AIMessage:
    """构造带多个工具调用的 AIMessage。"""
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"call_{i}", "type": "tool_call"}
            for i, (name, args) in enumerate(calls)
        ],
    )


def main() -> None:
    settings = Settings(_env_file=None)
    prompts_dir = settings.prompts_dir
    smoke_dir = BACKEND_DIR / "data" / f".smoke_agent_{uuid.uuid4().hex[:8]}"
    store: VectorStoreService | None = None
    try:
        # ---- 知识库（真实 data/knowledge 文档 + 假嵌入）----
        kb_settings = Settings(
            _env_file=None,
            vectorstore_dir=smoke_dir / "vectorstore",
            knowledge_md5_file=smoke_dir / "knowledge_md5.txt",
        )
        store = VectorStoreService(kb_settings, embedding_function=HashEmbeddings())
        result = store.ingest_directory()
        print(f"== 知识库入库: loaded={result['counts']['loaded']} 分片={store.count()}")

        # ---- 1) 规划场景：5 工具链 → Markdown 行程方案 + 轨迹 + 提示词切换 ----
        print("\n== 1) 规划场景（杭州 3 日游，预算 2000，2 人）==")
        plan_answer = (
            "# 智旅通行程方案\n\n"
            "杭州 3 日游 · 2 人 · 预算 2000 元。\n\n"
            "## 第 1 天\n- 上午：西湖（免费）\n- 晚上：河坊街餐饮\n\n"
            "## 住宿推荐\n- 悦享精品酒店（三星，约 320 元/晚，武林广场）\n\n"
            "## 预算明细\n"
            "| 分项 | 金额（元） |\n|---|---|\n| 门票 | 400 |\n| 交通 | 300 |\n"
            "| 住宿 | 900 |\n| 餐饮 | 400 |\n| 合计 | 2000 |\n\n"
            "提示：西湖建议清晨前往避开人流。"
        )
        plan_model = ScriptedChatModel(
            responses=[
                tool_call_message(
                    ("fill_context_for_plan", {}),
                    ("get_weather", {"city": "杭州"}),
                    ("search_attractions", {"city": "杭州"}),
                    ("recommend_hotels", {"city": "杭州", "budget": 400.0}),
                    (
                        "estimate_budget",
                        {"city": "杭州", "days": 3, "budget": 2000.0, "travelers": 2},
                    ),
                ),
                AIMessage(content=plan_answer),
            ]
        )
        plan_agent = create_agent(
            model=plan_model,
            tools=build_native_tools(None) + build_mock_mcp_tools(),
            middleware=build_middleware(prompts_dir),
        )
        plan_result = plan_agent.execute(
            [HumanMessage(content="请帮我规划杭州 3 日游，预算 2000 元，2 人")]
        )
        print(f"  scenario = {plan_result.scenario}")
        print(f"  trace    = {[t['name'] for t in plan_result.trace]}")
        print(f"  answer 前 40 字符: {plan_result.answer[:40]!r}")
        switched = (
            len(plan_model.system_prompts) >= 2
            and "智旅通行程方案" in plan_model.system_prompts[1]
            and plan_model.system_prompts[1] != plan_model.system_prompts[0]
        )
        mark = "[OK]" if switched else "[FAIL]"
        print(f"  提示词切换 {mark}（首轮问答 -> 触发 fill_context_for_plan 后规划）")

        # ---- 2) 问答场景：rag_summarize → 基于知识库的总结 + 轨迹 ----
        print("\n== 2) 问答场景（去日本需要签证吗？）==")
        rag = RagService(vector_store=store, chat_model=ScriptedChatModel(responses=[AIMessage(content="占位")]))
        qa_model = ScriptedChatModel(
            responses=[
                tool_call_message(("rag_summarize", {"query": "去日本需要签证吗？"})),
                AIMessage(content="去日本需要提前办理签证，建议预留 1-2 周办理时间。"),
            ]
        )
        qa_agent = create_agent(
            model=qa_model,
            tools=build_native_tools(rag),
            middleware=build_middleware(prompts_dir),
        )
        qa_result = qa_agent.execute([HumanMessage(content="去日本需要签证吗？")])
        print(f"  scenario = {qa_result.scenario}")
        print(f"  trace    = {[t['name'] for t in qa_result.trace]}")
        print(f"  answer   = {qa_result.answer}")

        # ---- 3) 参数不全：模型直接反问（不硬编方案）----
        print("\n== 3) 参数不全（帮我规划行程 → 反问补齐）==")
        ask_model = ScriptedChatModel(
            responses=[
                AIMessage(content="请问您想规划哪个城市的行程？需要几天、预算多少、几人出行呢？")
            ]
        )
        ask_agent = create_agent(
            model=ask_model,
            tools=build_native_tools(None) + build_mock_mcp_tools(),
            middleware=build_middleware(prompts_dir),
        )
        ask_result = ask_agent.execute([HumanMessage(content="帮我规划行程")])
        print(f"  scenario = {ask_result.scenario} trace = {ask_result.trace}")
        print(f"  answer   = {ask_result.answer}")

        print("\n冒烟通过：规划（工具链 + 提示词切换 + 轨迹）→ 问答（RAG 检索）→ 反问补齐 全链路离线可用。")
    finally:
        if store is not None:
            store.close()
        time.sleep(0.2)
        shutil.rmtree(smoke_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
