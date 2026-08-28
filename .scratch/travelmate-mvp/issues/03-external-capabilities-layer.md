# 03: 外部能力层（预算 + mock MCP）

**What to build:** 外部能力就位：`estimate_budget` 预算计算服务（门票/交通/住宿/餐饮分项估算，纯逻辑）；本地 mock MCP server（FastMCP，stdio）暴露天气/景点/酒店 3 个工具，返回结构化假数据；工具契约离线可测（入参校验、返回结构断言）。

**Blocked by:** 01: 项目骨架与配置

**Status:** resolved

- [x] 预算服务正确计算正常/边界/缺失项场景，pytest 全绿
- [x] mock MCP server 可通过 stdio 启动并列举 3 个工具（名称与描述符合约定）
- [x] 3 个工具的入参与返回结构契约测试通过（离线，无 key、无外网）
- [x] 为 amap 真实模式的替换边界预留明确接口（同工具名/同参数形状）

## Answer

实现摘要（commit: 见本 ticket 提交）：

1. **预算服务** `backend/app/services/budget_service.py`：纯函数 `estimate(city, days, budget=None, travelers=1) -> BudgetEstimate`（frozen dataclass，人民币整数元）。分项 = 城市基准单价（每人每天，公开契约表 `CITY_DAILY_PROFILES`）× 天数 × 人数；合计 = 分项之和。预算优先：`budget < 自然合计` 时按自然比例压缩（最大余数法保证合计恰等于预算整数元，小数预算截断）并提示"预算有限…"；充足/未指定分别提示"预算充足/未指定预算"。边界：days<=0、travelers<=0、budget<0、城市为空均抛 `BudgetError`（业务异常，ValueError 子类）。
2. **mock MCP server** `backend/app/services/mock_mcp_server.py`：官方 `mcp` 包 FastMCP（mcp==1.29.1），stdio 传输（`python -m app.services.mock_mcp_server`）。3 个工具名与参数形状固定（与真实高德 server 的替换边界，供 ticket 04 经 langchain-mcp-adapters 复用）：`get_weather(city)`、`search_attractions(city)`、`recommend_hotels(city, budget=None)`。工具函数本体为纯 Python 函数（无 MCP 依赖、可离线直测），注册集中在 `create_server()`；Mock 数据覆盖杭州/北京/上海/成都/广州 + 未知城市兜底，返回结构稳定。
3. **契约测试** `backend/tests/test_external.py`（39 个用例）：预算正常值（手工计算期望）/边界/异常分支；工具函数入参校验与返回结构断言（直接调用函数本体）；MCP 注册（工具列表 3 个、描述非空、参数形状：city 必填、budget 可选）；另含进程内 `create_server().call_tool("get_weather", …)` 分发链路验证。
4. **依赖** `backend/requirements.txt` 新增 `langchain-mcp-adapters==0.3.2`、`mcp==1.29.1`（venv 实测版本）。
5. **偏离与原因**：验收要求的"用 mcp.client.stdio 实际连接并调用 get_weather"在本沙箱会话无法执行——asyncio 的 Windows 子进程传输需要创建 `\\.\pipe\` 双工命名管道（`_winapi.CreateFile`），沙箱按策略拒绝（WinError 5，与 pytest.ini 记载的 tempfile ACL 限制同源）。已用进程内 `call_tool` 验证工具注册→分发→结构化文本的完整 MCP 链路作为离线替代；stdio 冒烟脚本保留在 `.pip-tmp-ticket03/smoke_mcp.py`（未提交），在沙箱外正常终端执行 `& .venv\Scripts\python.exe .pip-tmp-ticket03\smoke_mcp.py` 即可验证 stdio 链路。
