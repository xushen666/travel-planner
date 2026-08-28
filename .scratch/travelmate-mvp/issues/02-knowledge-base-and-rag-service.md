# 02: 知识库 + RAG 服务

**What to build:** 旅行知识库数据（5 份中文文档：杭州 3 日游攻略、北京经典景点与行程、签证办理指南、旅行安全与健康、行李清单与出行准备）；向量化入库闭环（启动自动扫描 + MD5 去重 + `POST /api/kb/reload` 手动重载返回计数）；`rag_summarize` 服务（检索 top-k + 基于参考资料的总结链，遵守"只依据参考资料"约束）。

**Blocked by:** 01: 项目骨架与配置

**Status:** resolved

- [x] 5 份知识文档就绪，覆盖问答与规划所需的常识性旅行知识
- [x] 首次启动全部入库，再次启动跳过（MD5 去重），日志可见
- [x] `POST /api/kb/reload` 返回每文件处理结果与计数
- [x] rag_summarize 服务：注入假模型可离线验证"检索 → 拼上下文 → 总结"链路与提示词契约
- [x] 知识库无内容时给出明确错误而非静默失败

## Answer

实现摘要（ticket 02，commit `feat(travel-agent): ticket 02 知识库 + RAG 服务`）：

**交付物**
- `data/knowledge/`：5 份中文旅行知识文档（杭州 3 日游攻略、北京经典景点与行程、签证办理指南、旅行安全与健康、行李清单与出行准备），每份 28-33 条编号条目、30-50 行、基于常识的真实内容。
- `backend/app/services/vector_store.py`：`VectorStoreService`——Chroma 持久化（persist 目录可配置）、`RecursiveCharacterTextSplitter`（chunk_size=200/chunk_overlap=20，可在 config 调整）、txt/md 用 `TextLoader`、pdf 用 `PyPDFLoader`、文件级 MD5 去重（清单 `backend/data/knowledge_md5.txt`，可配置）、embedding 可注入（默认模型工厂 `DashScopeEmbeddings` text-embedding-v4）；`KnowledgeBaseEmptyError` 保证空库明确报错。
- `backend/app/services/rag_service.py`：`RagService`——`retriever.invoke(query)` 取 top-k → 拼接"参考资料【n】：内容|元数据" → `PromptTemplate`（`data/prompts/rag_summarize.txt`，仅中文/纯文本/不编造约束）→ 聊天模型 → `StrOutputParser`；chat_model 可注入。
- `backend/app/services/model_factory.py`：模型工厂（ADR-0003 落地），`create_embedding_model` / `create_chat_model`，缺密钥抛 `MissingApiKeyError`。
- `backend/app/api/kb.py`：`POST /api/kb/reload` 挂到现有 `api_router`（路径 `/api/kb/reload`，见下方偏离说明），返回每文件结果 + 计数；缺嵌入密钥返回 503 明确错误。
- `backend/app/main.py`：lifespan 启动自动入库钩子，缺 DASHSCOPE_API_KEY 时 warning 跳过（不崩溃），入库结果 info 日志。
- `backend/tests/`：新增 `conftest.py`（HashEmbeddings/FakeChatModel/KbWorkspace 夹具）、`test_vector_store.py`（8 例）、`test_rag_service.py`（5 例），并在 `test_api.py`/`test_config.py` 追加契约测试（6 例）。
- `backend/scripts/smoke_kb.py`：离线冒烟脚本（假嵌入闭环）。

**验证结果**
- 全量 pytest：84 passed（含 ticket 01 的 27 个 + ticket 03 并行提交的 test_external.py 39 个），2 warnings（langchain-community 停维护提示、starlette TestClient 弃用提示）。
- 离线冒烟：5 文档首载 46 chunks → 二次入库全 skipped（向量数 46→46）→ 检索 top-k=3 返回跨文档分片 → 假模型总结链输出 1174 字符提示词 → API reload 返回 skipped 计数。

**偏离与原因**
1. `langchain-dashscope==0.1.8` 与 langchain-core 1.x 不兼容（其 `__init__.py` 引用已移除的 `langchain_core.pydantic_v1`，import 即失败），嵌入模型改从 `langchain_community.embeddings.dashscope` 导入 `DashScopeEmbeddings`（同一类，社区维护路径），并在 requirements.txt 注明不列入该包。
2. 知识文档为 .md，属纯文本，加载归入 `TextLoader`（与 .txt 同分支）；PDF 分支用 `PyPDFLoader`（单页模式），测试用手工构造的最小合法 PDF 验证。
3. 路径契约：ticket 01 的 `/health` 挂在根路径（无 /api 前缀，其测试锁定），故 kb 路由以 `prefix="/api"` 挂入 `api_router`，满足 ticket 02 的 `/api/kb/reload` 契约；实现时曾误以为 FastAPI 0.141.1 嵌套路由失效，实为前缀不匹配，无框架缺陷。
4. 工作区存在并行 ticket 03 提交（69fb334，预算 + mock MCP），其 `test_external.py` 与 requirements.txt 增量被保留，未受影响；本 ticket 提交仅含自身路径。
