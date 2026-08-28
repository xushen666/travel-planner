# 01: 项目骨架与配置

**What to build:** 智旅通工程的地基：backend/frontend 双层目录就位；pydantic-settings 配置层（.env 驱动：模型名、检索 k、数据与提示词路径、EXTERNAL_PROVIDER、密钥变量名）；统一日志（控制台 + 按天文件）；全局异常处理（统一错误结构）；`GET /health` 返回服务与配置状态。应用可启动、健康检查可用。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] 后端目录结构按分层约定建立（api/agents/models/services/config/logging/main）
- [ ] 配置层从 .env 读取全部可配置项，缺密钥时给出明确启动提示而非崩溃
- [ ] 统一日志同时输出控制台与文件，级别可配置
- [ ] 全局异常处理器返回统一错误结构（HTTP 状态码 + 可读 message）
- [ ] `GET /health` 返回 200 与版本/配置摘要
- [ ] pytest 覆盖配置加载与 /health 契约
