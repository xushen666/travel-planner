"""RAG 总结服务契约测试（ticket 02）。

缝合点：RagService 公共接口——检索 → 拼上下文 → 提示词 → 模型 → 解析器
的全链路输出，以及提示词契约（prompts/rag_summarize.txt 的存在与变量）。
全部离线：HashEmbeddings + FakeChatModel；提示词文件使用真实文件
（提示词本身是契约的一部分）。

期望值来源：ticket 02 验收标准（"只依据参考资料总结、仅中文、纯文本、
不编造"约束）。
"""

from __future__ import annotations

import pytest
from langchain_core.prompts import PromptTemplate

from app.services.rag_service import RagService
from app.services.vector_store import KnowledgeBaseEmptyError


class TestRagChain:
    """总结链契约：假模型固定输出穿透链路，且提示词收到拼接好的上下文。"""

    def test_summarize_returns_model_output_and_feeds_context(
        self, kb_workspace, hash_embeddings, fake_chat_model
    ) -> None:
        kb_workspace.write_doc(
            "行李清单与出行准备.md",
            "随身行李应放证件、现金与电子设备；充电宝须随身携带、严禁托运。",
        )
        store = kb_workspace.create_store(hash_embeddings)
        store.ingest_directory()
        rag = RagService(vector_store=store, chat_model=fake_chat_model)

        out = rag.summarize("出行前随身行李要放什么？")

        # 链路输出 = 假模型固定回答（StrOutputParser 透传）
        assert out == fake_chat_model.answer
        # 模型实际收到的提示词 = 检索结果拼成的参考资料 + 用户问题
        prompt_text = "\n".join(fake_chat_model.received)
        assert "参考资料【1】" in prompt_text
        assert "随身行李" in prompt_text
        assert "出行前随身行李要放什么？" in prompt_text

    def test_context_format_uses_numbered_references(
        self, kb_workspace, hash_embeddings, fake_chat_model
    ) -> None:
        from langchain_core.documents import Document

        store = kb_workspace.create_store(hash_embeddings)
        rag = RagService(vector_store=store, chat_model=fake_chat_model)
        docs = [
            Document(page_content="第一条内容", metadata={"source": "a.md"}),
            Document(page_content="第二条内容", metadata={"source": "b.md"}),
        ]
        context = rag.build_context(docs)
        assert "参考资料【1】：第一条内容|" in context
        assert "参考资料【2】：第二条内容|" in context
        assert "a.md" in context and "b.md" in context


class TestPromptContract:
    """提示词契约：文件存在、变量齐备、约束关键词齐全。"""

    def test_prompt_file_exists_with_required_variables(self, kb_workspace) -> None:
        prompt_path = kb_workspace.settings().prompts_dir / "rag_summarize.txt"
        assert prompt_path.exists(), "prompts/rag_summarize.txt 必须存在（ticket 02 交付物）"
        template = PromptTemplate.from_file(prompt_path, encoding="utf-8")
        assert set(template.input_variables) == {"context", "question"}

    def test_prompt_contains_constraints(self, kb_workspace) -> None:
        prompt_path = kb_workspace.settings().prompts_dir / "rag_summarize.txt"
        text = prompt_path.read_text(encoding="utf-8")
        # 验收标准：只依据参考资料 / 仅中文 / 纯文本 / 不编造
        assert "参考资料" in text
        assert "中文" in text
        assert "纯文本" in text
        assert "编造" in text


class TestEmptyKnowledgeBase:
    """知识库无内容时给出明确错误而非静默失败（ticket 02 验收项）。"""

    def test_summarize_empty_kb_raises_clear_error(
        self, kb_workspace, hash_embeddings, fake_chat_model
    ) -> None:
        store = kb_workspace.create_store(hash_embeddings)
        rag = RagService(vector_store=store, chat_model=fake_chat_model)
        with pytest.raises(KnowledgeBaseEmptyError, match="知识库为空"):
            rag.summarize("杭州有什么好玩的？")
