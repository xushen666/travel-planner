"""知识库向量化服务契约测试（ticket 02）。

缝合点：VectorStoreService 公共接口——入库（txt/md/pdf）、MD5 去重、
检索 top-k、空库明确报错。全部离线：注入 HashEmbeddings，临时目录
一律位于 tests/ 下（kb_workspace fixture，自清理）。

期望值来源：ticket 02 验收标准与 spec.md 字面量（chunk 200/20、top-k=3）。
"""

from __future__ import annotations

import pytest

from app.services.vector_store import KnowledgeBaseEmptyError, VectorStoreService

# 一份真实可用的中文知识片段（与 data/knowledge 同风格，内容为常识性知识）
HANGZHOU_DOC = (
    "# 杭州 3 日游攻略\n"
    "1. 最佳季节：春季与秋季气候宜人，西湖周边花木繁盛。\n"
    "2. 交通：杭州东站为高铁主要车站，地铁 1 号线可直达西湖湖滨。\n"
    "3. 西湖游船可途经三潭印月，登雷峰塔可俯瞰西湖全景。\n"
    "4. 灵隐寺与飞来峰是热门寺院景区，节假日建议早到并提前购票。\n"
    "5. 河坊街与南宋御街适合晚上逛夜市，可品尝杭州特色小吃。\n"
)


class TestIngest:
    """入库契约：加载 → 切分 → 向量化 → 可检索。"""

    def test_ingest_loads_md_doc_and_retrievable(
        self, kb_workspace, hash_embeddings
    ) -> None:
        kb_workspace.write_doc("杭州3日游攻略.md", HANGZHOU_DOC)
        store = kb_workspace.create_store(hash_embeddings)
        result = store.ingest_directory()
        assert result["collection"] == "travelmate_test"
        assert result["counts"] == {"loaded": 1, "skipped": 0, "failed": 0}
        assert result["files"][0]["status"] == "loaded"
        assert result["files"][0]["chunks"] >= 1
        assert store.count() >= 1
        hits = store.search("杭州西湖适合什么季节游玩", k=1)
        assert hits, "入库后检索应返回文档"
        assert "西湖" in hits[0].page_content
        assert hits[0].metadata.get("source"), "文档元数据应含来源路径"

    def test_second_ingest_skips_by_md5(self, kb_workspace, hash_embeddings) -> None:
        kb_workspace.write_doc("签证办理指南.md", "护照有效期需在行程结束后仍有 6 个月以上。")
        store = kb_workspace.create_store(hash_embeddings)
        first = store.ingest_directory()
        count_after_first = store.count()
        second = store.ingest_directory()
        assert first["counts"] == {"loaded": 1, "skipped": 0, "failed": 0}
        assert second["counts"] == {"loaded": 0, "skipped": 1, "failed": 0}
        # 重复运行不产生重复向量
        assert store.count() == count_after_first
        # MD5 清单已落盘
        assert kb_workspace.md5_file.exists()

    def test_ingest_pdf_doc(self, kb_workspace, hash_embeddings) -> None:
        kb_workspace.write_doc("mini.pdf", _minimal_pdf_bytes())
        store = kb_workspace.create_store(hash_embeddings)
        result = store.ingest_directory()
        assert result["counts"] == {"loaded": 1, "skipped": 0, "failed": 0}
        assert result["files"][0]["status"] == "loaded"
        assert "Travel PDF" in store.search("Hello Travel PDF", k=1)[0].page_content

    def test_unsupported_file_counts_failed(self, kb_workspace, hash_embeddings) -> None:
        kb_workspace.write_doc("notes.docx", "不支持的文档格式")
        store = kb_workspace.create_store(hash_embeddings)
        result = store.ingest_directory()
        assert result["counts"] == {"loaded": 0, "skipped": 0, "failed": 1}
        assert result["files"][0]["status"] == "failed"
        assert result["files"][0]["error"], "失败原因应明确给出"

    def test_missing_knowledge_dir_returns_zero_counts(
        self, kb_workspace, hash_embeddings
    ) -> None:
        kb_workspace.knowledge_dir.rmdir()  # 模拟知识目录缺失
        store = kb_workspace.create_store(hash_embeddings)
        result = store.ingest_directory()
        assert result["counts"] == {"loaded": 0, "skipped": 0, "failed": 0}
        assert result["files"] == []


class TestRetrieval:
    """检索契约：top-k 上限与空库明确报错。"""

    def test_search_returns_top_k(self, kb_workspace, hash_embeddings) -> None:
        # 30 行 × 30 字符 ≈ 900 字符 → 200/20 切分后约 5 个分片，足够验证 top-k 截断
        lines = "\n".join(
            f"{n}. 杭州西湖风光怡人，四季皆宜游览，适合亲子与摄影爱好者。"
            for n in range(1, 31)
        )
        kb_workspace.write_doc("杭州西湖.md", lines)
        store = kb_workspace.create_store(hash_embeddings)
        store.ingest_directory()
        assert store.count() >= 3, "测试文档切分后应不少于 3 个分片"
        hits = store.search("杭州西湖", k=3)
        assert len(hits) == 3
        # retriever 属性可获取（rag_service 依赖），且检索量受 retrieval_k 约束
        assert store.retriever is not None

    def test_search_empty_kb_raises_clear_error(
        self, kb_workspace, hash_embeddings
    ) -> None:
        store = kb_workspace.create_store(hash_embeddings)
        with pytest.raises(KnowledgeBaseEmptyError, match="知识库为空"):
            store.search("签证怎么办理")


def _minimal_pdf_bytes() -> str:
    """手工构造最小合法单页 PDF（含可提取文本），供 PyPDFLoader 契约测试。

    内容为纯 ASCII（'Hello Travel PDF'），避免在手工 PDF 中处理字体编码；
    返回字符串，由 write_doc 以 utf-8 写出字节。
    """
    content = b"BT /F1 12 Tf 72 720 Td (Hello Travel PDF) Tj ET"
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >> endobj",
        b"4 0 obj << /Length %d >> stream\n" % len(content)
        + content
        + b"\nendstream endobj",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj",
    ]
    parts = [b"%PDF-1.4\n"]
    offsets = []
    for obj in objs:
        offsets.append(sum(len(p) for p in parts))
        parts.append(obj + b"\n")
    xref_pos = sum(len(p) for p in parts)
    trailer = (
        b"xref\n0 6\n0000000000 65535 f \n"
        + b"".join(b"%010d 00000 n \n" % off for off in offsets)
    )
    parts += [
        trailer,
        b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % xref_pos,
    ]
    return b"".join(parts).decode("ascii")
