"""ticket 02 离线冒烟：假嵌入走通"入库 → reload → 检索"闭环。

运行方式（在 backend/ 目录下）：
    & "<venv python>" scripts/smoke_kb.py

说明：
- 全程离线：HashEmbeddings 确定性假嵌入 + 本地 Chroma，无密钥、无外网；
- 知识文档使用真实的 data/knowledge/ 五份中文旅行知识文档；
- 向量库与 MD5 清单放在 backend/data/.smoke_* 隔离目录，结束后自清理；
- 假嵌入不做语义匹配，检索返回的"相关度"仅用于验证链路可用性。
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
from langchain_core.messages import AIMessage, BaseMessage  # noqa: E402
from langchain_core.outputs import ChatGeneration, ChatResult  # noqa: E402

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


class FakeChatModel(BaseChatModel):
    """固定回答假模型：验证 RAG 总结链离线可用。"""

    @property
    def _llm_type(self) -> str:
        return "fake-chat-model"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        prompt = "\n".join(str(m.content) for m in messages if m.content)
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content=f"【冒烟总结】假模型收到 {len(prompt)} 字符提示词（含参考资料与问题）。"
                    )
                )
            ]
        )


def main() -> None:
    smoke_dir = BACKEND_DIR / "data" / f".smoke_{uuid.uuid4().hex[:8]}"
    store: VectorStoreService | None = None
    try:
        settings = Settings(
            _env_file=None,
            vectorstore_dir=smoke_dir / "vectorstore",
            knowledge_md5_file=smoke_dir / "knowledge_md5.txt",
        )
        store = VectorStoreService(settings, embedding_function=HashEmbeddings())

        print("== 1) 首次入库（data/knowledge 五份中文文档）==")
        first = store.ingest_directory()
        print("counts:", first["counts"])
        for f in first["files"]:
            print(f"  - {f['path']} [{f['status']}] chunks={f['chunks']}")
        print("向量分片总数:", store.count())

        print("\n== 2) 再次入库（MD5 去重 → 应全部 skipped，向量数不变）==")
        before = store.count()
        second = store.ingest_directory()
        print("counts:", second["counts"])
        print(f"向量分片总数: {before} → {store.count()}")

        print("\n== 3) 检索 top-k（假嵌入，仅验证链路）==")
        hits = store.search("杭州西湖适合什么季节游玩？", k=3)
        for h in hits:
            snippet = h.page_content.replace("\n", " ")[:36]
            print(f"  * {snippet} ... | {h.metadata.get('source')}")

        print("\n== 4) RAG 总结链（假模型）==")
        rag = RagService(vector_store=store, chat_model=FakeChatModel())
        print("  answer:", rag.summarize("杭州西湖适合什么季节游玩？"))

        print("\n== 5) API POST /api/kb/reload（TestClient 离线）==")
        from fastapi.testclient import TestClient

        from app.main import create_app

        app = create_app(settings)
        app.state.vector_store = store
        resp = TestClient(app).post("/api/kb/reload")
        print("  status:", resp.status_code)
        print("  body:", resp.json()["counts"])

        print("\n冒烟通过：入库 → 去重 → 检索 → 总结 → reload 全链路离线可用。")
    finally:
        if store is not None:
            store.close()
        time.sleep(0.2)
        shutil.rmtree(smoke_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
