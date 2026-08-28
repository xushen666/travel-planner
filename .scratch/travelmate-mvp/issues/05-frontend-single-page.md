# 05: 单页前端（frontend 独立目录）

**What to build:** frontend/ 独立目录下的单页应用：行程规划视图（表单：目的地/天数/预算/偏好 → 结果页：行程 Markdown 渲染 + 预算明细 + 工具轨迹时间线）；旅行问答视图（对话流，多轮）；视觉仿参考项目（简洁卡片式）；由后端静态挂载访问。

**Blocked by:** 04: Agent 双闭环（核心切片）

**Status:** resolved

- [x] 规划表单提交后展示完整行程方案（Markdown 渲染 + 预算表 + 轨迹时间线）
- [x] 问答视图支持多轮对话并展示回答与轨迹
- [x] 加载态与错误态（统一错误结构提示）处理完整
- [x] 页面为独立 frontend/ 目录，无框架依赖，可直接用浏览器打开调试

## Answer

**创建/修改文件**
- `frontend/index.html`（新增内容，替换 ticket 01 占位页）：独立单页应用，内联 CSS/JS 无框架。两个 Tab 视图：行程规划（目的地/出行日期/天数/预算/偏好表单 → 结果区：行程方案 Markdown 渲染 + 预算明细表提取区 + 工具轨迹折叠时间线）与旅行问答（对话气泡 + 多轮 history 累积回传 + 每条回答下方的折叠轨迹）。行为：fetch POST /api/chat；加载态（按钮禁用+文案"规划中…/思考中…"）；错误态统一解析 `{detail}`（含 422 数组结构）展示；空响应处理（提示"助手未返回内容"）；轻量 Markdown 渲染函数（标题/列表/表格/代码块/加粗）。
- `backend/app/main.py`：`mount_frontend()` 静态挂载 frontend/（目录取 `settings.frontend_dir`，可经 `FRONTEND_DIR` 覆盖；存在才挂载，缺失打 warning 跳过）；`FrontendStaticMount`（挂载点 "/"，html=True，GET / 与 /index.html 均返回页面，未命中文件时 PARTIAL 降级不遮蔽后续路由）；放开本地 CORS 支持 file:// 直开调试。
- `backend/tests/test_frontend_static.py`（新增 4 测试）：静态挂载契约（GET /、/index.html 200 HTML）+ 目录缺失跳过挂载并告警 + 页面契约守卫（页面中 fetch URL/字段与 /api/chat 契约一致）。

**验证结果**
- 全量 pytest：115 passed（原 111 + 本 ticket 新增 4），0 failed，2 warnings（langchain-community 停维护、starlette TestClient 弃用，均非本 ticket 引入）。
- uvicorn 冒烟（127.0.0.1:8010，Python urllib）：GET / → 200 text/html 且含「智旅通 TravelMate」；GET /index.html → 200 text/html；GET /health → 200；POST /api/chat → 503 可读结构（无密钥预期），证明静态挂载未遮蔽 API 路由。
- JS 语法检查：内联 <script> 经 `node --check` 通过。
- 人工验收路径（无法自动化浏览器交互，需人工确认）：① 打开 http://127.0.0.1:8010/ → 行程规划 Tab 填表单点"开始规划" → 结果区出现 Markdown 行程方案 + 预算明细表 + 可折叠工具轨迹时间线；② 切"旅行问答"Tab 连续提问 → 多轮气泡上下文正确、每条回答下方有轨迹；③ 停掉后端再提交 → 出现统一错误提示；④ 直接用浏览器打开 `frontend/index.html`（file://）→ 页面正常渲染，API 调用回退到 http://127.0.0.1:8010（需后端运行 + CORS）。

**TDD 红绿切片**
1. 红：新增 test_frontend_static.py 后 4 项全失败（GET / 404 未挂载、占位页缺契约字段、无跳过告警）→ 实现 mount_frontend + 页面 → 绿。
2. 红：既有 test_unhandled_exception_returns_unified_500（create_app 后追加 /boom 路由）在普通 `app.mount("/", StaticFiles)` 下被遮蔽（404）→ 改为 FrontendStaticMount 条件挂载（未命中文件 PARTIAL 降级）→ 全绿且未改任何既有测试。

**偏离与原因**
1. 静态挂载未用裸 `app.mount("/", StaticFiles(...))`，而是 `FrontendStaticMount`（Mount 子类，文件存在才 FULL 匹配）：裸挂载会遮蔽 create_app 之后注册的路由，破坏既有测试 test_api.py::test_unhandled_exception_returns_unified_500 契约；条件挂载保留该契约且不修改任何既有测试，行为等价（/api/* 仍优先、未知路径仍 404 {"detail":"Not Found"}）。
2. 额外放开 CORS（allow_origins=["*"]，本地开发）：ticket 验收含"可直接用浏览器打开调试"，file:// 直开时跨域调后端需要 CORS；正式部署应收紧，已在代码注释说明。
3. 预算明细区从 answer Markdown 中提取表格独立渲染（行程方案卡片保留完整 Markdown 含表格），方案无表格时显示提示——贴合"预算明细区"验收项且不依赖 LLM 输出固定格式。
4. 提交 hash：`5771392`（feat(travel-agent): ticket 05 单页前端）。
