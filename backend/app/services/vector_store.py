"""知识库向量化服务（ticket 02）。

职责（领域词汇：知识库）：
- 扫描 knowledge_dir 下的旅行知识文档（txt/md/pdf）入库；
- txt/md 用 TextLoader、pdf 用 PyPDFLoader（langchain_community）加载，
  再经 RecursiveCharacterTextSplitter（chunk_size=200 / chunk_overlap=20，
  可在配置调整）切分，向量化写入 Chroma；
- 文件级 MD5 去重：已入库文件（md5 清单）跳过，重复运行不产生重复向量；
- 提供检索入口（retriever / search）；知识库无内容时抛出明确错误
  （KnowledgeBaseEmptyError）而非静默返回空结果。

embedding_function 可注入：测试注入确定性假嵌入实现全离线验证；
默认为 None 时从模型工厂取 DashScopeEmbeddings（text-embedding-v4，
ADR-0003），缺 DASHSCOPE_API_KEY 时抛 MissingApiKeyError。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_chroma import Chroma
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import VectorStoreRetriever
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import Settings
from app.logging_conf import logger
from app.services.model_factory import create_embedding_model

# 文本类扩展名（含 Markdown）用 TextLoader；PDF 用 PyPDFLoader；其余视为不支持
_TEXT_EXTENSIONS = {".txt", ".md"}
_PDF_EXTENSIONS = {".pdf"}


class KnowledgeBaseEmptyError(RuntimeError):
    """知识库无可检索内容时抛出的明确错误（而非静默返回空结果）。"""


@dataclass
class FileIngestResult:
    """单个知识文件的入库结果（reload 接口逐文件返回）。"""

    path: str  # 相对 knowledge_dir 的路径
    status: str  # loaded | skipped | failed
    chunks: int = 0  # 本次新增分片数（skipped/failed 为 0）
    error: str | None = None  # failed 时的原因


class VectorStoreService:
    """知识库向量化服务：入库（MD5 去重）与检索。"""

    def __init__(
        self,
        settings: Settings,
        embedding_function: Embeddings | None = None,
    ) -> None:
        self.settings = settings
        self.collection_name = settings.collection_name
        self.retrieval_k = settings.retrieval_k
        self.chunk_size = settings.chunk_size
        self.chunk_overlap = settings.chunk_overlap
        self.knowledge_dir = Path(settings.knowledge_dir)
        self.persist_dir = Path(settings.vectorstore_dir)
        self.md5_file = Path(settings.knowledge_md5_file)

        if embedding_function is None:
            embedding_function = create_embedding_model(settings)
        self.embedding_function = embedding_function

        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
        )
        self._chroma = Chroma(
            collection_name=self.collection_name,
            embedding_function=self.embedding_function,
            persist_directory=str(self.persist_dir),
        )

    # ---- 文件与 MD5 去重 ----

    def _file_md5(self, path: Path) -> str:
        """计算文件内容 MD5（十六进制，分块读入避免大文件占内存）。"""
        digest = hashlib.md5()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _read_md5_manifest(self) -> set[str]:
        """读取已入库文件的 MD5 集合（清单文件不存在时为空集）。"""
        if not self.md5_file.exists():
            return set()
        return {
            line.strip()
            for line in self.md5_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }

    def _record_md5(self, md5_hex: str) -> None:
        """把文件 MD5 追加写入清单（先入库成功再记录，避免半途记录）。"""
        self.md5_file.parent.mkdir(parents=True, exist_ok=True)
        with self.md5_file.open("a", encoding="utf-8") as f:
            f.write(md5_hex + "\n")

    def _load_documents(self, path: Path) -> list[Document]:
        """按扩展名选择加载器：txt/md → TextLoader；pdf → PyPDFLoader。"""
        suffix = path.suffix.lower()
        if suffix in _TEXT_EXTENSIONS:
            return TextLoader(str(path), encoding="utf-8").load()
        if suffix in _PDF_EXTENSIONS:
            return PyPDFLoader(str(path), mode="single").load()
        return []

    def _split_documents(self, docs: list[Document]) -> list[Document]:
        """按 chunk_size/chunk_overlap 切分文档。"""
        return self._splitter.split_documents(docs)

    def ingest_file(self, path: Path) -> FileIngestResult:
        """入库单个文件（MD5 去重），返回处理结果。

        结果状态：
        - skipped：文件 MD5 已在清单中（重复运行跳过，不产生重复向量）；
        - failed：不支持的类型 / 加载失败 / 切分后无有效文本（带原因）；
        - loaded：成功向量化入库（chunks 为新增分片数）。
        """
        rel_str = str(path.relative_to(self.knowledge_dir))
        md5_hex = self._file_md5(path)
        if md5_hex in self._read_md5_manifest():
            logger.info("知识库跳过（MD5 已入库）: %s", rel_str)
            return FileIngestResult(path=rel_str, status="skipped")
        try:
            docs = self._load_documents(path)
            if not docs:
                return FileIngestResult(
                    path=rel_str, status="failed", error="不支持的文件类型或无可解析文本"
                )
            split_docs = self._split_documents(docs)
            if not split_docs:
                return FileIngestResult(
                    path=rel_str, status="failed", error="切分后无有效文本"
                )
            self._chroma.add_documents(split_docs)
            self._record_md5(md5_hex)
            logger.info("知识库入库成功: %s chunks=%d", rel_str, len(split_docs))
            return FileIngestResult(
                path=rel_str, status="loaded", chunks=len(split_docs)
            )
        except Exception as exc:  # noqa: BLE001 - 单文件失败不影响其余文件
            logger.error("知识库入库失败: %s (%s)", rel_str, exc)
            return FileIngestResult(path=rel_str, status="failed", error=str(exc))

    def ingest_directory(self) -> dict[str, Any]:
        """扫描 knowledge_dir 全部文档入库，返回汇总结果（reload 接口契约）。

        返回结构：
        {
          "collection": collection_name,
          "counts": {"loaded": n, "skipped": n, "failed": n},
          "files": [{"path", "status", "chunks", "error"}, ...],
        }
        """
        if not self.knowledge_dir.exists():
            logger.warning("知识库目录不存在，跳过入库: %s", self.knowledge_dir)
            return {
                "collection": self.collection_name,
                "counts": {"loaded": 0, "skipped": 0, "failed": 0},
                "files": [],
            }
        results: list[FileIngestResult] = []
        for path in sorted(self.knowledge_dir.iterdir()):
            if not path.is_file():
                continue
            results.append(self.ingest_file(path))
        counts = {
            "loaded": sum(1 for r in results if r.status == "loaded"),
            "skipped": sum(1 for r in results if r.status == "skipped"),
            "failed": sum(1 for r in results if r.status == "failed"),
        }
        return {
            "collection": self.collection_name,
            "counts": counts,
            "files": [
                {
                    "path": r.path,
                    "status": r.status,
                    "chunks": r.chunks,
                    "error": r.error,
                }
                for r in results
            ],
        }

    # ---- 检索 ----

    @property
    def retriever(self) -> VectorStoreRetriever:
        """top-k 检索器（rag_service 经此取参考文档，k = retrieval_k）。"""
        return self._chroma.as_retriever(search_kwargs={"k": self.retrieval_k})

    def count(self) -> int:
        """当前知识库向量分片总数（0 表示知识库为空）。"""
        return len(self._chroma.get()["ids"])

    def search(self, query: str, k: int | None = None) -> list[Document]:
        """按查询检索 top-k 参考文档；知识库为空时抛出明确错误。"""
        if self.count() == 0:
            raise KnowledgeBaseEmptyError(
                "知识库为空：尚无向量化文档。请先执行入库（重启服务自动入库，"
                "或调用 POST /api/kb/reload）后再检索。"
            )
        return self._chroma.similarity_search(query, k=k or self.retrieval_k)

    def close(self) -> None:
        """释放底层 Chroma 资源（关闭 sqlite 连接，Windows 下测试清理用）。"""
        client = getattr(self._chroma, "_client", None)
        close = getattr(client, "close", None)
        if close is not None:
            try:
                close()
            except Exception:  # noqa: BLE001 - 关闭失败不阻断测试清理
                pass
