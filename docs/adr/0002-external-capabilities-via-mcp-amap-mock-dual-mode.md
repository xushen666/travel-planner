# ADR-0002: 外部能力经 MCP 协议接入（高德真实 server + 本地 mock server 双模式）

外部能力（天气/景点/酒店）经 MCP 协议暴露为 Agent 工具。真实模式：`uvx amap-mcp-server` 启动高德 MCP server（env `AMAP_MAPS_API_KEY`），经 `langchain-mcp-adapters` 的 `MultiServerMCPClient` 加载，等价参考项目的 `MCPTool(auto_expand=True)`，获得 `amap_maps_weather`、`amap_maps_text_search` 等真实工具。离线模式：本地 FastMCP mock server 提供同组工具。`EXTERNAL_PROVIDER=amap|mock` 配置切换，默认 mock。

与参考项目保持同构的高德 MCP 接入，同时保留离线可测性（pytest 不依赖外网与 key）。Unsplash MCP 本期不接：其用途是给参考项目的结果页配图，MVP 无图片/地图展示；二期做可视化时在客户端增加一个 server 条目即可。明确划界：MVP 不接 Unsplash、不做多 Agent、不引入真实 API 直连。
