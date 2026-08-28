# ADR-0001: 单 Agent + 统一入口 + 中间件动态提示词切换

采用单个 LangChain `create_agent` 实例与统一 `POST /api/chat` 入口：Agent 自主判断问答/规划意图，规划意图经 `fill_context_for_plan` 工具触发 `wrap_tool_call` 中间件在 `runtime.context` 置位，`dynamic_prompt` 中间件据此切换提示词。

参考项目（hello-agents 第十三章）用 HelloAgents 框架的 4 个 Agent（景点/天气/酒店/规划）分工协作。MVP 规模下多 Agent 的编排成本（角色定义、协作协议、消息路由）超过收益；LangChain 新版 `create_agent` 的中间件机制已在智扫通项目验证可行。已知代价：模型可能误判意图，以强提示词约束与工具调用上限兜底；切换为双端点方案的改动成本低（新增路由 + context 直传），可逆性中等。
