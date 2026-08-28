# 智旅通 TravelMate

面向旅行场景的智能问答与行程规划助手：**LangChain 单 Agent + RAG 知识库 + MCP 工具接入**（FastAPI 后端 + 原生单页前端）。

一句话：输入"帮我规划杭州 3 日游，预算 2000，喜欢历史文化"，系统调用天气 / 景点 / 酒店 / 预算工具，生成带**每日安排与预算明细表**的 Markdown 行程方案；直接提问"去杭州旅行需要办签证吗？"，系统检索**知识库**给出可靠回答。

---

## 项目简介

| 项目 | 说明 |
| --- | --- |
| 产品名 | 智旅通 TravelMate |
| 核心能力 | 两个闭环共用统一入口：**旅行知识问答**（知识库检索总结）与**行程规划**（MCP 工具链生成行程方案） |
| 技术栈 | Python 3.12 · FastAPI · LangChain 1.x（`create_agent`）· Chroma · MCP（真实高德 server / 本地 mock 双模式）· DeepSeek `deepseek-v4-flash` + DashScope `text-embedding-v4` |
| 工程化 | pydantic-settings 配置 · 统一日志与异常 · pytest 115 个离线契约测试 · Docker 部署 · 工具轨迹可观测 |
| 文档 | 架构决策见 `docs/adr/0001~0003.md`；领域词汇见 `CONTEXT.md`；规格与分票见 `.scratch/travelmate-mvp/` |

**关键设计**（详见 ADR）：
- **单 Agent + 场景提示词切换**（ADR-0001）：不用多 Agent 编排，模型经 `fill_context_for_plan` 工具触发中间件在问答 / 规划两套提示词间切换；
- **MCP 双模式**（ADR-0002）：外部能力（天气 / 景点 / 酒店）经 MCP 协议接入，`EXTERNAL_PROVIDER=mock` 本地离线 / `=amap` 真实高德；
- **双提供商模型**（ADR-0003）：聊天用 DeepSeek `deepseek-v4-flash`（性价比高），嵌入用 DashScope `text-embedding-v4`（中文检索质量好），换模型只改配置。

> 偏差记录：mock 模式当前实现为**纯函数注入**（不经 MCP stdio 传输）——本环境沙箱禁止命名管道所致；FastMCP server 注册保留，沙箱外可平滑迁移（原因与迁移路径见 spec.md Further Notes）。

---

## 架构图

```mermaid
flowchart LR
    U[用户] -->|浏览器| F[前端 frontend/index.html<br/>原生 HTML+JS 单页]
    F -->|POST /api/chat 统一入口| A[FastAPI 后端<br/>/health · /api/chat · /api/kb/reload]
    A --> AG[单 Agent<br/>langchain create_agent]
    AG --> MW[中间件<br/>场景提示词切换 qa ⇄ plan<br/>fill_context_for_plan 触发]
    MW --> T1[rag_summarize<br/>知识库检索总结]
    MW --> T2[estimate_budget<br/>预算纯逻辑]
    MW --> T3[fill_context_for_plan<br/>场景开关]
    MW --> T4[MCP 工具适配层<br/>amap 真实 / mock 离线]
    T1 --> KB[(Chroma 向量库<br/>data/knowledge 文档<br/>启动入库 · MD5 去重)]
    T2 --> BS[BudgetService<br/>分项压缩 · 预算优先]
    T4 --> AM[高德 MCP server<br/>uvx amap-mcp-server<br/>需 AMAP_API_KEY]
    T4 --> MK[本地 mock server<br/>FastMCP 离线纯函数]
```

数据流（以规划为例）：表单提交 → `POST /api/chat` → Agent 判断为规划意图 → 调用 `fill_context_for_plan` 触发提示词切换 → 依次调用天气 / 景点 / 酒店 / 预算工具 → 生成 Markdown 行程方案 → 响应 `{answer, trace, scenario}` → 前端渲染方案与**工具轨迹时间线**。

---

## 目录导览

```
travel-agent/
├── Dockerfile / docker-compose.yml / .dockerignore   # 部署（ticket 06）
├── README.md                                          # 本文档
├── .env.example                                       # 环境变量示例（严禁提交真实密钥）
├── backend/                                           # FastAPI 后端
│   ├── app/
│   │   ├── main.py            # 应用工厂、lifespan（启动自动入库）、静态挂载前端
│   │   ├── config.py          # pydantic-settings 配置（.env 驱动）
│   │   ├── logging_conf.py    # 统一日志（控制台 + 按天文件，密钥脱敏）
│   │   ├── api/               # 路由：/health、/api/chat、/api/kb/reload
│   │   ├── agents/            # 单 Agent（travel_agent）+ 工具（tools）+ 中间件（middleware）
│   │   ├── models/            # Pydantic 数据模型（schemas）+ 模型工厂（factory）
│   │   └── services/          # 知识库（vector_store/rag_service）、预算（budget_service）、mock MCP（mock_mcp_server）
│   ├── tests/                 # pytest 115 个离线契约测试
│   ├── scripts/               # 冒烟脚本：smoke_kb（离线入库）、smoke_agent（离线双闭环）、smoke_real（真实模型）
│   ├── requirements.txt       # 依赖清单（版本锁定）
│   └── pytest.ini
├── data/
│   ├── knowledge/             # 5 份旅行知识文档（杭州/北京/签证/安全/行李）
│   └── prompts/               # qa_prompt / plan_prompt / rag_summarize_prompt
├── frontend/index.html        # 单页前端（原生 HTML+JS，无框架）
└── docs/
    ├── adr/                   # ADR-0001~0003 架构决策记录
    └── agents/                # issue tracker 约定
```

---

## 快速开始

### 方式一：本地运行（mock 模式，零配置）

mock 模式使用内置假数据（天气 / 景点 / 酒店），**无需任何密钥**即可启动：

```bash
# 1) 创建虚拟环境并安装依赖
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt

# 2) 复制环境变量示例（mock 模式可以一个 key 都不填）
cp .env.example .env        # Windows: copy .env.example .env

# 3) 启动服务（工作目录 backend）
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

浏览器打开 <http://127.0.0.1:8000/> 即可使用 Web UI（行程规划 + 旅行问答两个视图）。也可以直接用浏览器打开 `frontend/index.html`（file:// 直开，后端已放开本地 CORS）。

> 前端 API 地址：默认**同源**（后端静态挂载，走相对路径）；file:// 直开时回退 `http://127.0.0.1:8000`。后端端口不同时，修改 `frontend/index.html` 顶部的 `API_BASE` 常量即可（review P1-4）。

> 说明：mock 模式下未配置 DEEPSEEK_API_KEY 时，应用照常启动（`GET /health` 正常），调用 `/api/chat` 会返回 503 可读错误提示补齐密钥——这是"缺密钥可启动、用时才报错"的刻意设计（ticket 01）。

### 方式二：Docker 一键启动

```bash
docker compose up --build -d
curl http://127.0.0.1:8000/health
```

- 镜像基于 `python:3.12-slim`，工作目录 `/backend`，`CMD` 读取 `HOST`/`PORT` 环境变量（compose 已注入，默认 `0.0.0.0:8000`；review P1-5）；
- `data/knowledge` 与 `data/prompts` 绑定挂载：改文档 / 提示词后调用 `POST /api/kb/reload` 即可热更新，无需重建镜像；
- `backend/data`（向量库 `vectorstore` + MD5 去重清单 `knowledge_md5.txt`）用命名卷 `travelmate_data` 持久化，容器重建不丢已入库数据、不重复入库（review P0-1）；
- `.env` 经 `env_file` 注入（`required: false`：没有 `.env` 时 mock 模式也能启动）；镜像内不包含任何密钥；
- 本镜像面向 API 服务，前端经 compose **只读挂载**进容器（`./frontend:/frontend:ro`，默认开启），容器内即可访问 Web UI；镜像内置 `uv`，容器内同样支持 amap 真实模式（`uvx amap-mcp-server`）。

### 方式三：真实模式（真实模型 + 真实高德）

编辑 `.env`：

```env
# 模型密钥（聊天 + 嵌入）
DEEPSEEK_API_KEY=sk-xxxx
DASHSCOPE_API_KEY=sk-xxxx

# 外部能力切换为真实高德（默认 mock）
EXTERNAL_PROVIDER=amap
# 高德开放平台 Web 服务密钥（https://console.amap.com 免费注册）
AMAP_API_KEY=xxxx
```

重启服务后：聊天模型走 DeepSeek `deepseek-v4-flash`，知识库用 DashScope `text-embedding-v4` 向量化，外部能力经 `uvx amap-mcp-server` 加载真实高德工具（首次启动会自动下载该 server）。未配置 `AMAP_API_KEY` 时保持 mock 模式，外部能力降级但其余功能不受影响。

---

## API 契约

统一对话入口 `POST /api/chat`：问答与规划两个闭环共用，前端与客户端只对接一个接口。

| 端点 | 方法 | 请求体 | 响应体 | 说明 |
| --- | --- | --- | --- | --- |
| `/health` | GET | — | `{"status","app","version","provider","kb": {"loaded","docs","detail"}}` | 健康检查（不含任何密钥字段；`kb.detail` 为 `ingested`/`missing_key`/`not_loaded`，spec L41） |
| `/api/chat` | POST | `{"message": str, "history": [{"role","content"}]?}` | `{"answer", "trace": [{"name","args","result"}], "scenario": "qa"\|"plan"}` | 统一对话入口（问答 + 规划） |
| `/api/kb/reload` | POST | — | `{"collection","counts":{"loaded","skipped","failed"},"files":[...]}` | 知识库手动重载（MD5 去重） |

**`/api/chat` 响应字段**：
- `answer`：模型最终回答（问答为总结文本；规划为 Markdown 行程方案，含每日安排与预算明细表）；
- `trace`：工具轨迹（工具名 / 入参 / 结果摘要，截断至 120 字符），用于可观测与前端渲染"生成过程"；
- `scenario`：场景标识 `qa`（旅行知识问答）或 `plan`（行程规划）。

**错误契约**（统一 JSON `{"detail": ...}`）：`422` 参数校验失败（message 为空等）；`503` 能力不可用（缺模型密钥 / 知识库为空）；`500` 未处理异常（详情只写服务端日志）。

**curl 示例**：

```bash
# 健康检查
curl http://127.0.0.1:8000/health

# 旅行知识问答（多轮：history 回传之前的对话）
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "去杭州旅行需要办签证吗？"}'

# 行程规划
curl -X POST http://127.0.0.1:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "帮我规划杭州3日游，预算2000，喜欢历史文化"}'

# 知识库手动重载（改完 data/knowledge 下的文档后调用）
curl -X POST http://127.0.0.1:8000/api/kb/reload
```

> Windows cmd 下 JSON 内嵌中文与引号转义较繁琐，建议用 PowerShell 的 `Invoke-RestMethod` 或直接用前端页面 / Python `urllib` 调试。

---

## 测试

```bash
cd backend
# 使用项目虚拟环境中的 Python
& "<venv>/Scripts/python.exe" -m pytest
```

- 当前 **115 个测试全绿**（2 个 warning：`langchain-community` 停维护提醒、starlette TestClient 弃用提醒，均非本项目引入）；
- **完全离线**：测试注入假模型 / 假嵌入 / 假服务，不依赖密钥与外网，CI 可直接跑；
- 测试哲学：只测外部行为契约（HTTP 边界 / Agent 执行边界 / 纯逻辑 / MCP 契约），不测 LLM 输出内容；
- 冒烟脚本：`scripts/smoke_agent.py`（离线双闭环）、`scripts/smoke_kb.py`（离线入库）、`scripts/smoke_real.py`（真实模型端到端，需密钥）。

---

## 与参考项目（hello-agents 第十三章「智能旅行助手」）的差异

参考项目为 HelloAgents 框架的多 Agent + Vue 3 完整应用；本项目在其主干上做了**规模收敛与工程化增强**，保留"行程规划 + 预算明细 + MCP 接高德"，新增"知识库问答闭环"，砍掉多 Agent 与 Vue（详见 spec.md 与 ADR）。

| 维度 | 参考项目（hello-agents 第 13 章） | 本项目（智旅通 TravelMate） |
| --- | --- | --- |
| 智能体框架 | HelloAgents（自研框架） | LangChain 1.x `create_agent` |
| 智能体结构 | 4 个专用 Agent（景点 / 天气 / 酒店 / 规划）分工协作 | **单 Agent** + 中间件场景提示词切换（ADR-0001） |
| 后端入口 | `POST /api/trip/plan`（单次规划） | **统一 `POST /api/chat`**（问答 + 规划双闭环，多轮对话） |
| 前端 | Vue 3 + TypeScript + Ant Design Vue + 地图可视化 | 原生 HTML + JS 单页（无框架，后端静态挂载） |
| 外部能力 | 高德 MCP + Unsplash 图片 API（直连） | 高德 MCP **双模式**（真实 amap / 本地 mock 离线切换，ADR-0002）；MVP 不接 Unsplash |
| 知识库 | 无（规划只用外部实时数据） | **RAG 问答闭环**：Chroma + MD5 去重 + `/api/kb/reload` 热更新 |
| 预算计算 | 前端按 LLM 输出计算 | `estimate_budget` 工具纯逻辑估算（分项压缩、预算优先） |
| 输出格式 | 结构化 JSON（TripPlan） | Markdown 行程方案 + 结构化 `{answer, trace, scenario}` |
| 可观测 | 无工具轨迹 | **工具轨迹**（trace：工具名 / 入参 / 结果摘要）随响应返回 |
| 自动化测试 | 无 | pytest 115 个离线契约测试 |
| 部署 | 前后端分离手动启动 | Dockerfile + docker-compose 一键启动（卷挂载热更新 + 向量库持久化） |
| 离线可运行 | 否（强依赖高德 / Unsplash key） | **是**（mock 模式零配置启动） |

**取舍理由**（面试可用）：MVP 规模下多 Agent 的编排成本（角色定义、协作协议、消息路由）超过收益；单 Agent + 提示词切换在 `create_agent` 中间件机制下已验证可行，且切换为双端点方案的改动成本低（可逆性中等，ADR-0001）。

---

## 面试要点

1. **单 Agent vs 多 Agent 的取舍**：何时该拆多 Agent？本项目为什么用单 Agent + 场景提示词切换？（规模 / 编排成本 / 可逆性）
2. **MCP 是什么、解决了什么问题**：工具接入标准化（Host-Client-Server 三层）；`langchain-mcp-adapters` 的 `MultiServerMCPClient` 如何加载工具；mock / amap 双模式如何保证离线可测且与真实工具契约对齐（ADR-0002）。
3. **RAG 工程细节**：为什么用 MD5 去重（重复启动不产生重复向量）？chunk_size / chunk_overlap 怎么定？向量库持久化与热更新怎么做？
4. **双提供商模型选型**：聊天（DeepSeek `deepseek-v4-flash`）与嵌入（DashScope `text-embedding-v4`）为何混用两家？（性价比 + 中文检索质量，纯配置驱动，ADR-0003）
5. **契约测试哲学**：只测外部行为、注入替身（假 LLM / 假嵌入）离线全绿——CI 不依赖密钥与外网；为什么"不测 LLM 输出内容"。
6. **可观测设计**：工具轨迹（工具名 / 入参 / 结果摘要截断）如何让用户信任生成结果、让开发者调试 Agent。
7. **工程安全**：密钥 Optional + 懒加载（缺 key 应用照常启动，用时才报 503）；日志脱敏；`.env` 严禁入库（`.gitignore` + `.dockerignore` 双保险）。
8. **部署**：Dockerfile 分层缓存（先装依赖再拷代码）、非 root 运行、向量库命名卷持久化、知识库绑定挂载热更新。

---

## 验收记录（ticket 06 真实冒烟）

**环境**：本机 venv（Python 3.12）· uvicorn `127.0.0.1:8011` · `EXTERNAL_PROVIDER=mock`（amap 真实模式待高德 key）
**模型**：聊天 `ChatDeepSeek(deepseek-v4-flash)` · 嵌入 `DashScopeEmbeddings(text-embedding-v4)`
**知识库**：启动自动入库 5 份文档、46 个分片，`loaded=5 skipped=0 failed=0`（真实 text-embedding-v4，经本地代理）

| 请求 | 输入 | scenario | 工具轨迹 | 耗时 | 回答长度 | 观察 |
| --- | --- | --- | --- | --- | --- | --- |
| 问答 | 「去杭州旅行需要办签证吗？」 | `qa` | `[rag_summarize]` | 11.10s | 415 字符 | 回答先说明签证要求取决于身份（中国大陆居民 / 港澳台 / 外国公民），因知识库未命中用户具体身份而**反问补齐身份信息**，未编造政策 |
| 规划 | 「帮我规划杭州3日游，预算2000，喜欢历史文化」 | `plan` | `[fill_context_for_plan, get_weather, search_attractions, recommend_hotels, estimate_budget]`（5 个工具） | 17.93s | 1485 字符 | 生成完整 Markdown 行程方案：概览（目的地 / 天数 / 预算 / 主题）+ 3 天每日安排 + 住宿推荐表 + **预算明细表**（门票 240 / 交通 180 / 住宿 900 / 餐饮 450 / 合计 1770，≤ 2000 提示"预算充足"）+ 实用提示 |

**观察与结论**：
- 场景切换中间件工作正常：规划请求自动触发 `fill_context_for_plan` 后切换到规划提示词，`scenario=plan`；
- 工具链完整：天气 → 景点 → 酒店 → 预算，回答引用了工具返回的真实数值（如灵隐寺 45 元、西湖免费）；
- 预算表由 `estimate_budget` 工具驱动（合计 1770 元与工具输出一致），而非模型编造；
- 复测时规划请求耗时波动较大（17.93s → 41.74s），属真实模型延迟波动；
- 小观察：模型中 `recommend_hotels` 传入的是总预算 2000（非每晚预算），不影响验收，属可优化点；
- **amap 真实模式未验证**：本机无 `AMAP_API_KEY`，留待用户注册高德开放平台 key 后验证（`EXTERNAL_PROVIDER=amap`）。

---

## 已知限制与后续（Out of Scope，见 spec.md）

- 无地图可视化、行程编辑、PDF / 图片导出（二期）；
- 无流式输出（SSE，二期）；无用户体系 / 鉴权 / 多租户；
- amap 真实高德工具链仅人工冒烟验证，不做自动化测试（依赖外部）；
- Docker 镜像面向 API 服务，前端经 compose 只读挂载进容器（默认开启，容器内即可访问 Web UI）。
