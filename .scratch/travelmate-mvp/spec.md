# TravelMate MVP 规格（智旅通 MVP）

Status: ready-for-agent

## Problem Statement

学习者已完成的"智扫通"RAG Agent demo 需要重构为一个可写进简历的工程化项目。参考 hello-agents 第十三章"智能旅行助手"（FastAPI + Vue + 多 Agent + MCP 调高德/Unsplash），但参考项目规模超出个人能力边界。需要一个更小、更可靠、离线可验证的 langchain + RAG 项目，先形成 MVP 闭环，再持续演进。

## Solution

构建"智旅通 TravelMate"：面向旅行场景的智能助手 Web 应用。FastAPI 后端提供统一对话入口；单 Agent 经场景提示词切换支撑两个闭环——旅行知识问答（知识库检索）与行程规划（MCP 工具链：天气/景点/酒店/预算）。外部能力经 MCP 协议接入（高德真实 server 与本地 mock server 双模式，配置切换）。单页 HTML 前端仿参考项目（表单页 → 结果页）。工程化要素：pydantic-settings 配置、统一日志与异常处理、pytest 全层离线测试、Docker 部署、README 架构文档。

## User Stories

1. As 旅行用户, I want 在表单输入目的地/天数/预算/偏好并点击规划, so that 系统生成完整行程方案
2. As 旅行用户, I want 看到行程方案（每日安排、景点/酒店/餐饮、预算明细表）, so that 出行前有完整参考
3. As 旅行用户, I want 看到 Agent 的工具调用轨迹, so that 理解方案生成过程并信任结果
4. As 旅行用户, I want 直接提问旅行知识（签证/攻略/安全/行李）, so that 获得基于知识库的可靠回答
5. As 旅行用户, I want 多轮对话追问, so that 逐步深入理解
6. As 旅行用户, I want 参数不全时助手反问补齐（如缺目的地）, so that 不必一次输入完整
7. As 开发者, I want 通过统一 POST /api/chat 入口调用两个闭环, so that 前端与客户端集成简单
8. As 开发者, I want API 返回结构化 JSON（回答/轨迹/场景标识）, so that 前端可靠渲染
9. As 开发者, I want 无高德 key 时系统仍可运行（mock 模式）, so that 开发与测试不阻塞
10. As 开发者, I want 有高德 key 时切换真实数据（amap 模式）, so that 演示真实能力
11. As 开发者, I want 知识库启动自动入库且 MD5 去重, so that 重复启动不产生重复向量
12. As 开发者, I want 知识库变更后经 API 手动重载, so that 无需重启服务
13. As 开发者, I want 模型配置只改 .env, so that 换模型不换代码
14. As 开发者, I want pytest 离线全绿, so that CI 可自动验证
15. As 开发者, I want 统一异常响应格式, so that 前端可一致处理错误
16. As 运维, I want docker-compose 一键启动, so that 部署简单
17. As 简历读者, I want README 含架构图与快速开始, so that 项目可被快速理解

## Implementation Decisions

- **架构**：单 LangChain `create_agent` 实例；统一 `POST /api/chat` 入口；规划意图经 `fill_context_for_plan` 工具触发 `wrap_tool_call` 中间件置位 runtime.context，`dynamic_prompt` 中间件切换提示词（见 ADR-0001）。
- **模型**：聊天 = `ChatDeepSeek("deepseek-v4-flash")`（DEEPSEEK_API_KEY）；嵌入 = DashScope `text-embedding-v4`（DASHSCOPE_API_KEY）；模型经工厂 + 配置创建（见 ADR-0003）。
- **MCP 工具适配层**：`langchain-mcp-adapters` 的 `MultiServerMCPClient` 加载工具；amap 模式以 `uvx amap-mcp-server` 启动真实 server（env `AMAP_MAPS_API_KEY`，自动展开 `amap_maps_weather`、`amap_maps_text_search` 等工具）；mock 模式由本地 FastMCP server 提供同组工具；`EXTERNAL_PROVIDER=amap|mock` 配置切换，默认 mock（见 ADR-0002）。
- **Agent 工具清单**：MCP 工具（天气/景点/酒店）+ 原生工具 `rag_summarize`（知识库检索总结）、`estimate_budget`（预算计算，真实逻辑）、`fill_context_for_plan`（场景切换开关）。
- **知识库**：`data/knowledge/` 下 5 个中文文档（杭州 3 日游攻略、北京经典景点与行程、签证办理指南、旅行安全与健康、行李清单与出行准备）；启动自动入库（MD5 去重）+ `POST /api/kb/reload` 手动重载。
- **检索**：Chroma（langchain-chroma）collection，top-k=3，RecursiveCharacterTextSplitter（chunk 200 / overlap 20，沿用智扫通已验证参数）。
- **API 契约**：`POST /api/chat`（body: message + history[]）→ `{answer, trace[], scenario}`；`GET /health` → 服务与知识库状态；`POST /api/kb/reload` → 重载结果。响应非流式 JSON；trace 为工具调用链（工具名/入参/结果摘要）。
- **行程方案输出**：Markdown（规划提示词约束结构：概览、每日安排、景点/酒店/餐饮、预算明细表）。
- **配置**：pydantic-settings；.env 支持（DEEPSEEK_API_KEY / DASHSCOPE_API_KEY / AMAP_API_KEY / EXTERNAL_PROVIDER / 模型名 / 检索 k / 路径）。
- **日志与异常**：统一 logger（控制台 + 按天文件）；全局异常 handler 返回统一错误结构（HTTP 状态码 + 可读 message）。
- **前端**：独立 `frontend/` 目录（原生 HTML + JS，不引入框架），两个视图：行程规划（表单 → 结果，含行程 Markdown 渲染与工具轨迹时间线）、旅行问答（对话流）；视觉仿参考项目。后端以可配置路径静态挂载该目录，未来迁移 Vue 或独立前端服务时后端零改动。
- **提示词**：qa_prompt（客服/攻略人设）、plan_prompt（行程规划师人设）、rag_summarize_prompt（只基于参考资料的总结约束），均为中文。

## Testing Decisions

- **测试哲学**：只测外部行为（契约），不测实现细节；不测 LLM 输出内容本身（不可控）。
- **主缝合点（最高 seam）**：HTTP API 边界——FastAPI TestClient + 依赖注入假 Agent，覆盖用户故事验收（请求/响应契约、错误处理、轨迹结构）。
- **次缝合点**：Agent 执行边界——注入假 LLM 返回固定工具调用序列，验证工具编排与场景提示词切换（中间件行为）。
- **纯逻辑缝合点**：BudgetService 分项预算计算（正常值/边界/缺失项）。
- **MCP 缝合点**：mock server 工具函数契约（入参/返回结构）离线单测；高德真实 server 仅冒烟验证。
- **待测模块**：config、tools、services（budget、mock server）、agent（middleware）、api 路由。
- **测试先例**：智扫通 `tests/test_react_agent.py` 的 FakeAgent 模式（注入替身验证流式/去重逻辑）可复用为 API 层假 Agent 的雏形。

## Out of Scope

- 地图可视化、行程编辑、PDF/图片导出（二期）
- Unsplash MCP 接入（二期做可视化时）
- 多 Agent 协作（保持单 Agent，见 ADR-0001）
- 流式输出 SSE（二期）
- 真实高德数据的自动化测试（依赖外部，仅冒烟）
- 用户体系、鉴权、多租户
- 前端框架（保持原生 HTML/JS，不引入 Vue）

## Further Notes

- 高德开放平台 key 注册（console.amap.com，免费，手机验证）是唯一人工前置步骤；无 key 期间以 mock 模式全量开发与测试。
- 首次启动 amap 模式会经 uvx 从 PyPI 下载 amap-mcp-server（需网络）。
- 项目位于 `LangchainRAG开发/travel-agent`，保持现有 git 仓库内、不嵌套独立仓库。
- 工程化要素的讲解与面试话术随实施过程逐项产出（学习者视角）。
- 参考项目对照：功能上保留"行程规划 + 预算明细"，新增"知识库问答"；架构上保留"MCP 工具接入"，砍掉多 Agent 与 Vue 前端。
- **偏差记录（review 修复轮）**：mock 模式实现为纯函数注入而非 MCP 传输，原因: 本环境沙箱禁止 stdio 命名管道；FastMCP server 保留供沙箱外使用；未来可平滑迁移。
- **Backlog（review 修复轮，只记录不实现）**：MD5 清单原子追加（当前追加写非原子，进程中断可能产生半行/乱序）；文档修改后按源清理旧向量（当前只增不删，改文档会产生残留向量）；知识库目录递归扫描（当前仅扫描顶层）；脱敏覆盖扩展到未配置进 Settings 的密钥（当前仅脱敏 Settings.secret_values() 中的三个 key）。
