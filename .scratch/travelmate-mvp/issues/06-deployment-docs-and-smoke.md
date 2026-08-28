# 06: 部署、文档与真实冒烟

**What to build:** 部署与交付面：Dockerfile（python slim + uvicorn）与 docker-compose（知识库挂载、向量库持久化 volume、.env 注入）；README 架构文档（架构图、快速开始、API 说明、目录导览、与参考项目的差异、面试要点）；真实冒烟：EXTERNAL_PROVIDER=amap 接线验证（需高德 key）与 deepseek-v4-flash 真实端到端调用（需用户提供 key 后执行）。

**Blocked by:** 04: Agent 双闭环（核心切片）

**Status:** resolved

- [ ] docker-compose 一键启动，health 通过，向量库数据持久化——**待人工 build 验证**：本机无 docker CLI，未实际 build，仅静态验证（详见 Answer）
- [x] README 含架构图（mermaid）、快速开始、API 契约表、目录导览、面试话术要点
- [ ] amap 模式冒烟：真实高德工具调用成功（有 key 时）——**待人工**：本机无 AMAP_API_KEY，留待用户注册高德 key 后验证（不阻塞交付）
- [x] 真实模型端到端冒烟：问答 + 规划各一次，输出质量达标（有 key 时）
- [x] 冒烟结果记录进日志/文档（模型、耗时、观察）——见 README「验收记录」与 backend/logs/agent.log

## Answer

**创建/修改文件**
- `Dockerfile`（新增）：python:3.12-slim；分层缓存（先装 requirements.txt 再拷代码）；容器路径与 config.py 的 PROJECT_ROOT 推导一致（知识库 /data/knowledge、提示词 /data/prompts、向量库 /backend/data/vectorstore）；非 root 用户（uid 1000）运行；`VOLUME /backend/data`（review P0-1：覆盖向量库与 MD5 清单）供 compose 命名卷持久化；`EXPOSE 8000`；`CMD` 经 `sh -c` 读取 `HOST`/`PORT` 环境变量（review P1-5：修复原先 CMD 不读取环境变量的无效配置），默认 0.0.0.0:8000（工作目录 /backend）。
- `.dockerignore`（新增）：排除 .env/运行产物/版本库/缓存，保证密钥与本地数据不入镜像。
- `docker-compose.yml`（新增）：服务 travelmate；build context 根目录；ports 8000:8000；env_file `.env`（`required: false`，无 .env 时 mock 零配置可启动）；volumes：`./data/knowledge` 与 `./data/prompts` 绑定挂载（热更新）+ `travelmate_data:/backend/data` 命名卷（review P0-1：持久化向量库与 MD5 清单）；healthcheck（python urllib 探 /health，端口读 PORT 环境变量）；restart unless-stopped。
- `README.md`（新增，中文）：项目简介、mermaid 架构图、快速开始（mock 零配置 / Docker / 真实模式三种）、API 契约表 + curl 示例、目录导览、测试说明（115 全绿离线）、与 hello-agents 第十三章差异表、面试要点清单、ticket 06 验收记录（含真实冒烟数据）。
- `backend/scripts/smoke_real.py`（新增）：真实模型端到端冒烟脚本（urllib 调本机服务），断言问答（scenario=qa、answer 非空）与规划（scenario=plan、trace 非空、answer 含行程内容），记录模型名/每请求耗时/trace 工具数/回答长度/观察；不含任何密钥。

**真实冒烟（用户已批准，本机 venv + uvicorn 127.0.0.1:8011，EXTERNAL_PROVIDER=mock）**
- 模型：ChatDeepSeek(deepseek-v4-flash) / DashScopeEmbeddings(text-embedding-v4)；知识库启动自动入库 5 文档 46 分片（loaded=5 failed=0）。
- 问答「去杭州旅行需要办签证吗？」→ scenario=qa，trace=[rag_summarize]，耗时 11.10s，回答 415 字符；回答先说明签证要求取决于身份并反问补齐，未编造政策。
- 规划「帮我规划杭州3日游，预算2000，喜欢历史文化」→ scenario=plan，trace=[fill_context_for_plan, get_weather, search_attractions, recommend_hotels, estimate_budget]（5 工具），耗时 17.93s，回答 1485 字符；Markdown 行程方案含概览/每日安排/住宿推荐表/预算明细表（合计 1770 ≤ 2000，「预算充足」）/实用提示。
- 复测耗时波动 17.93s→41.74s（真实模型延迟波动）；观察到 recommend_hotels 收到总预算 2000 而非每晚预算（可优化点，不影响验收）。
- amap 真实模式跳过：无 AMAP_API_KEY，**待用户注册高德 key 后验证**（对应上方未勾选项）。

**amap 真实模式验收（2026-08-27，用户注册高德 key 后复跑，异步链路修复后）**
- 前置缺陷与修复：amap 模式首次冒烟暴露 `StructuredTool does not support sync invocation`（MCP 工具仅支持异步调用，同步 agent 执行崩溃）→ 提交 `036aeda` 三层联动修复（中间件 async + execute_async + 懒加载异步化），pytest 122 全绿。
- 复跑结果（EXTERNAL_PROVIDER=amap，服务 127.0.0.1:8011）：
  - /health → provider=amap，kb loaded=46 docs=46 detail=ingested；
  - 问答「去杭州旅行需要办签证吗？」→ scenario=qa，trace=[rag_summarize]，耗时 14.27s，回答 384 字符；
  - 规划「帮我规划杭州3日游，预算2000，喜欢历史文化」→ scenario=plan，trace=[fill_context_for_plan, maps_weather, maps_text_search, estimate_budget, maps_text_search]，耗时 32.89s，回答 1832 字符，含「# 智旅通行程方案」标题、每日安排与预算明细表（Markdown 表格），预算要素齐全；
  - **真实高德工具（maps_weather / maps_text_search）进入工具链并返回真实数据**，全链路验收通过。
- 环境备注：DSH 沙箱会话内 MCP stdio 命名管道被禁（WinError 5），高德工具降级为知识库+预算完成规划（降级路径亦验证通过）；真实终端无此限制。

**Docker 验证情况**：静态验证（PyYAML 校验 + 路径核对），本机无 docker CLI，待人工 build 验证——已用 PyYAML 解析校验 compose 结构（服务/端口/volumes/env_file required:false/healthcheck/restart 全部符合规格），Dockerfile 路径映射经 config.py 推导核对（静态检查通过，不阻塞交付；review P1-5 修正验收勾选与实际证据不符）。

**TDD 红绿切片（ticket 06 为部署与文档交付，无新业务逻辑，采用验证驱动切片）**
1. 红：新建 smoke_real.py 的断言（scenario=qa/plan、trace 非空、answer 非空）在服务未配置密钥/未启动时失败（503 可读错误）→ 配置 .env 双 key + 启动服务后绿（qa 11.10s / plan 17.93s 均通过）。
2. 红：全量 pytest 基线（115 passed）→ 新增 smoke_real.py 与部署文件后回归仍 115 passed（无既有测试破坏）。
3. 红：README 验收记录占位（无数据）→ 真实冒烟采集数据后填入（模型/耗时/轨迹/观察）。

**偏离与原因**
1. Dockerfile 未按字面只复制 backend + data 两目录，另加 `.dockerignore`（排除 .env 与运行产物，防止密钥入镜像）与非 root 运行（安全实践）——不影响规格要求，属于必要的工程补充。
2. compose env_file 用长格式 `{path: .env, required: false}` 实现「存在时」注入：普通短格式在 .env 缺失时 compose 直接报错，无法满足「mock 零配置可启动」。
3. 镜像不打包前端（规格只要求 backend + data/prompts + data/knowledge）：README 与 compose 注释说明可用 `./frontend:/frontend:ro` 挂载获得 Web UI，API 服务不受影响。
4. spec.md 的 Status 未改动：issue-tracker.md 的 claimed/resolved 约定仅针对 ticket 文件，spec 不是 ticket（ticket 01~05 亦未改动 spec 状态）。
5. 冒烟后 travel-agent/.env 保留两行密钥（.gitignore 已忽略、不入库），便于学习者复跑；汇报中已说明。

**提交**：本 ticket 全部交付物随提交 `feat(travel-agent): ticket 06 部署、文档与真实冒烟` 入库（`git log --oneline -1` 查看 hash；本文件在提交后不再改动，避免 hash 自引用漂移）。
