"""RAG 总结服务（ticket 02）。

链路（领域词汇：旅行知识问答）：
retriever.invoke(query) 取 top-k → 拼接"参考资料【n】：内容|元数据"
→ PromptTemplate（data/prompts/rag_summarize.txt，仅中文、纯文本、
不编造约束）→ 聊天模型 → StrOutputParser。

chat_model 可注入：测试注入假模型即可离线验证"检索 → 拼上下文 → 总结"
链路与提示词契约；缺省时从模型工厂取 ChatDeepSeek（ADR-0003）。
"""

from __future__ import annotations

from pathlib import Path

from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate

from app.config import Settings
from app.services.model_factory import create_chat_model
from app.services.vector_store import KnowledgeBaseEmptyError, VectorStoreService


class RagService:
    """基于知识库检索的旅行知识总结服务。"""

    def __init__(
        self,
        vector_store: VectorStoreService,
        chat_model: BaseChatModel | None = None,
        prompt_path: Path | None = None,
        settings: Settings | None = None,
    ) -> None:
        """初始化总结链。

        参数:
            vector_store: 知识库向量化服务（提供 retriever 与 count）。
            chat_model: 聊天模型；缺省时经模型工厂创建（需 DEEPSEEK_API_KEY）。
            prompt_path: 提示词文件路径；缺省为 prompts_dir/rag_summarize.txt。
            settings: 仅当 chat_model 缺省时用于创建模型；缺省取 vector_store 的配置。
        """
        self.vector_store = vector_store
        if chat_model is None:
            settings = settings or vector_store.settings
            chat_model = create_chat_model(settings)
        self.model = chat_model

        if prompt_path is None:
            prompt_path = vector_store.settings.prompts_dir / "rag_summarize.txt"
        self.prompt_path = Path(prompt_path)
        self.prompt = PromptTemplate.from_file(self.prompt_path, encoding="utf-8")
        self.chain = self.prompt | self.model | StrOutputParser()

    def build_context(self, docs: list[Document]) -> str:
        """把检索结果拼接为提示词所需的"参考资料【n】：内容|元数据"文本。"""
        return "\n".join(
            f"参考资料【{i + 1}】：{doc.page_content}|{doc.metadata}"
            for i, doc in enumerate(docs)
        )

    def summarize(self, query: str) -> str:
        """检索 top-k → 拼上下文 → 总结链，返回纯文本总结。

        抛出:
            KnowledgeBaseEmptyError: 知识库无任何内容时（明确报错而非静默）。
        """
        if self.vector_store.count() == 0:
            raise KnowledgeBaseEmptyError(
                "知识库为空：尚无向量化文档，无法进行检索总结。"
                "请先执行入库（重启服务自动入库，或调用 POST /api/kb/reload）。"
            )
        docs = self.vector_store.retriever.invoke(query)
        context = self.build_context(docs)
        return self.chain.invoke({"question": query, "context": context})
