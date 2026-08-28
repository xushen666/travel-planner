# 04: Agent 双闭环（核心切片）

**What to build:** 统一 `POST /api/chat` 完成两个闭环：旅行知识问答（rag_summarize 检索回答）与行程规划（工具链：天气/景点/酒店/预算 → Markdown 行程方案含预算明细表）；`fill_context_for_plan` 工具 + wrap_tool_call/dynamic_prompt 中间件实现场景提示词切换；MCP 双模式加载（EXTERNAL_PROVIDER=amap|mock，默认 mock）；响应返回工具轨迹（工具名/入参/结果摘要）；参数不全时 Agent 反问补齐。注入假 LLM 可离线验证工具编排与提示词切换。

**Blocked by:** 02: 知识库 + RAG 服务；03: 外部能力层

**Status:** resolved

- [x] POST /api/chat 问答请求返回基于知识库的回答 + 轨迹（含 rag_summarize）
- [x] POST /api/chat 规划请求（如"杭州 3 日游，预算 2000"）返回 Markdown 行程方案（每日安排 + 预算明细表）+ 完整轨迹
- [x] 假 LLM 测试验证：fill_context_for_plan 调用后 dynamic_prompt 切换到规划提示词
- [x] EXTERNAL_PROVIDER=mock 默认离线可用；=amap 时加载高德 server 工具（无 key 时给出明确提示）
- [x] 参数不全时 Agent 追问补齐而非硬编
- [x] 统一错误处理：模型/工具/检索失败返回可读错误结构

## Answer

实现摘要（ticket 04，commit `feat(travel-agent): ticket 04 Agent 双闭环`）：

**交付物**
- `backend/app/models/factory.py`：模型工厂（ADR-0003 双提供商）——`chat_model`/`embedding_model`（别名 `create_chat_model`/`create_embedding_model`）：ChatDeepSeek（model=settings.chat_model_name）+ DashScopeEmbeddings（model=settings.embedding_model_name）；按需构建、缺密钥抛 `MissingApiKeyError`（工厂不崩溃，由启动钩子/路由降级）。实现自 ticket 02 的 `services/model_factory.py` 迁移，原路径保留为兼容层重导出（既有导入不破坏）。
- `backend/app/agents/tools.py`：原生工具（`rag_summarize` 调 rag_service 可注入、`estimate_budget` 调 budget_service 纯逻辑、`fill_context_for_plan` 场景开关无业务逻辑）+ MCP 双模式加载（mock 默认=纯函数包装离线可用；amap=`MultiServerMCPClient` stdio 起 `uvx amap-mcp-server`，env `AMAP_MAPS_API_KEY`，缺 key/连接失败 warning 降级返回空列表不崩溃）；`load_mcp_tools` 同步入口（asyncio.run）+ `load_mcp_tools_async` 供 async 上下文；`ToolUnavailableError` 能力不可用明确报错。
- `backend/app/agents/middleware.py`：`@wrap_tool_call monitor_tool`（记录工具名/入参/结果摘要；`fill_context_for_plan` 置 `runtime.context["plan"]=True`）、`@before_model log_before_model`（消息数 + 最后一条消息类型）、`@dynamic_prompt scenario_prompt_switch`（context["plan"] 为真 → 规划提示词，否则问答提示词）；`build_middleware(prompt_dir)` 读取 data/prompts 两套提示词装配。
- `backend/app/agents/travel_agent.py`：`create_agent(model, tools, middleware)` 包一层 langchain create_agent → `TravelAgent.execute(messages) -> AgentResult{answer, trace, scenario}`（从消息历史提取最终 AIMessage 文本与工具调用链 trace：工具名/入参/结果摘要，scenario=plan 当且仅当 trace 含 fill_context_for_plan）；`build_travel_agent(settings, ...)` API 装配入口（模型/服务/工具/中间件均可注入，测试全离线）。
- `backend/app/models/schemas.py` + `backend/app/api/chat.py`：POST /api/chat（body `{message, history|null}` → `{answer, trace[], scenario}`）；message 非空/role 合法由 Pydantic 校验（422）；history+新消息拼接传入 Agent；Agent 懒加载到 `app.state.agent`（缺密钥 503 可读错误）；模型/工具/检索能力不可用 → 503，其余异常 → 全局 500 统一结构。`api_router` 挂载（`/api/chat`），`main.py` lifespan 注释更新（Agent 懒加载，不在启动时创建）。
- `data/prompts/qa_prompt.txt`（旅行知识客服/攻略人设 + rag_summarize 说明 + ReAct 准则 + 参数不全反问 + 工具上限 5 次）、`data/prompts/plan_prompt.txt`（行程规划师人设 + 天气/景点/酒店/预算工具说明 + Markdown 输出要求含固定标题「# 智旅通行程方案」每日安排/住宿/预算明细表 + 参数不全先反问）。
- `backend/tests/`：新增 `test_agent.py`（13 例：问答/规划/参数不全/中间件装配/原生工具/MCP 加载）、`test_api_chat.py`（10 例：契约结构/history 拼接/422/500/503）、`test_models_factory.py`（6 例：双提供商工厂 + 缺密钥）。
- `backend/scripts/smoke_agent.py`：离线冒烟（假 LLM + 假嵌入），覆盖规划（5 工具链 + 提示词切换 + 轨迹）/ 问答（rag_summarize）/ 参数不全反问。

**验证结果**
- 全量 pytest：111 passed（ticket 01 的 27 + ticket 02/03 的 84 + 本 ticket 新增 29），2 warnings（langchain-community 停维护、starlette TestClient 弃用，均非本 ticket 引入）。
- 离线冒烟（scripts/smoke_agent.py）：知识库 5 文档 46 分片；规划场景 scenario=plan、trace=5 工具链、answer 以「# 智旅通行程方案」开头、提示词切换 [OK]（首轮问答 → fill_context_for_plan 后规划）；问答场景 scenario=qa、trace=[rag_summarize]；参数不全 scenario=qa、answer=追问文本。
- TDD 红绿切片：① 假 LLM 规划场景（5 工具调用序列）→ 断言 trace 全工具 + 提示词切换 + scenario=plan；② 假 LLM 问答场景（rag_summarize）→ 断言 trace/scenario=qa；③ /api/chat 契约（TestClient + 假 Agent）→ 断言结构/422/500/503。

**偏离与原因**
1. `services/model_factory.py` 实现迁至 `app/models/factory.py`（ticket 04 交付物路径），原路径改兼容层重导出——ticket 02 的 vector_store/rag_service/api/kb/测试均 import 该路径，迁移可零改动保持全绿；`chat_model`/`embedding_model` 以别名提供（ticket 04 命名契约），`create_*` 原名保留。
2. amap 真实 MCP 连接在本沙箱无法执行（stdio 需命名管道，WinError 5，与 ticket 03 Answer 同源）；离线测试只覆盖 mock 模式 + amap 缺 key 降级（warning + 空列表），真实连接路径按 spec.md 懒加载设计（首次请求时连接），未做自动化断言。
3. Agent 不在 lifespan 创建而是首次 /api/chat 请求懒加载（避免启动阶段因缺密钥崩溃，也避开 async lifespan 内 asyncio.run 的限制）；main.py 仅更新注释。
4. 工具调用上限 5 次以提示词约束实现（qa/plan 提示词均写明），未引入 ToolCallLimitMiddleware（保持中间件清单与 ticket 一致：monitor_tool / log_before_model / scenario_prompt_switch）。

