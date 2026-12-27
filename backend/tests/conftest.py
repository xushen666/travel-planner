"""共享测试夹具与替身（ticket 02）。

沙箱约束：本环境沙箱拒绝访问系统 TEMP（WinError 5），一切测试临时
目录一律放在 tests/ 下（参考 test_logging.py 的 log_dir fixture 写法），
绝不依赖系统 TEMP。

替身（替身概念见 spec.md 主缝合点）：HashEmbeddings 提供确定性假嵌入，
FakeChatModel 提供固定回答假模型，使"入库 → 检索 → 总结"链路全离线可测。
"""

from __future__ import annotations

import hashlib
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import pytest
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from app.config import Settings
from app.services.vector_store import VectorStoreService

# 测试集合名：chromadb 要求名称长度 3-512，以 [a-zA-Z0-9._-] 开头结尾
TEST_COLLECTION = "travelmate_test"


@pytest.fixture(autouse=True)
def isolate_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """离线测试仅使用默认配置和用例显式注入的环境变量。"""
    for field in Settings.model_fields:
        monkeypatch.delenv(field.upper(), raising=False)
        monkeypatch.delenv(field, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)


class HashEmbeddings(Embeddings):
    """确定性假嵌入（离线可复现）：文本 md5 哈希 → 16 维 0..1 向量。

    相同文本恒得相同向量，保证检索结果稳定可断言；不依赖外网与密钥。
    """

    dim: int = 16

    def _vector(self, text: str) -> list[float]:
        digest = hashlib.md5(text.encode("utf-8")).digest()
        return [b / 255.0 for b in digest[: self.dim]]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class FakeChatModel(BaseChatModel):
    """假聊天模型：固定返回 answer，并记录收到的提示词文本。

    用于离线验证 RAG 总结链"检索 → 拼上下文 → 提示词 → 模型 → 解析器"。
    """

    answer: str = "基于参考资料的固定总结（假模型）"
    received: list[str] = Field(default_factory=list)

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
        for msg in messages:
            if msg.content:
                self.received.append(str(msg.content))
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=self.answer))]
        )


@dataclass
class KbWorkspace:
    """项目内隔离的知识库测试工作区（自清理）。

    - knowledge_dir / vectorstore_dir / md5_file 全部位于 tests/ 下；
    - create_store() 统一创建 VectorStoreService 并登记，便于清理时
      先 close() 释放 Chroma 的 sqlite 文件锁，再删除目录（Windows 沙箱）。
    """

    knowledge_dir: Path
    vectorstore_dir: Path
    md5_file: Path
    _stores: list[VectorStoreService] = field(default_factory=list)

    def settings(self) -> Settings:
        """Hermetic 测试配置：不读 .env，路径全部指向本工作区。"""
        return Settings(
            _env_file=None,
            collection_name=TEST_COLLECTION,
            knowledge_dir=self.knowledge_dir,
            vectorstore_dir=self.vectorstore_dir,
            knowledge_md5_file=self.md5_file,
        )

    def create_store(
        self, embedding_function: Embeddings | None = None
    ) -> VectorStoreService:
        """创建 VectorStoreService（默认注入 HashEmbeddings）并登记清理。"""
        store = VectorStoreService(self.settings(), embedding_function=embedding_function)
        self._stores.append(store)
        return store

    def write_doc(self, filename: str, content: str) -> Path:
        """在知识目录写入一个知识文档（utf-8）。"""
        path = self.knowledge_dir / filename
        path.write_text(content, encoding="utf-8")
        return path

    def cleanup(self) -> None:
        """释放 Chroma 资源并删除整个工作区（best-effort）。"""
        for store in self._stores:
            store.close()
        self._stores.clear()
        time.sleep(0.1)
        shutil.rmtree(self.knowledge_dir.parent, ignore_errors=True)


@pytest.fixture
def hash_embeddings() -> HashEmbeddings:
    """确定性假嵌入（见 HashEmbeddings）。"""
    return HashEmbeddings()


@pytest.fixture
def fake_chat_model() -> FakeChatModel:
    """固定回答假聊天模型（见 FakeChatModel）。"""
    return FakeChatModel()


@pytest.fixture
def kb_workspace() -> Iterator[KbWorkspace]:
    """隔离的知识库工作区（项目内临时目录，测试后自清理）。"""
    base = Path(__file__).resolve().parent / f".tmp_kb_{uuid.uuid4().hex[:8]}"
    workspace = KbWorkspace(
        knowledge_dir=base / "knowledge",
        vectorstore_dir=base / "vectorstore",
        md5_file=base / "knowledge_md5.txt",
    )
    workspace.knowledge_dir.mkdir(parents=True)
    yield workspace
    workspace.cleanup()
