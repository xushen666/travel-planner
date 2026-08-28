# ADR-0003: 双提供商模型选型（deepseek-v4-flash + text-embedding-v4）

聊天模型使用 DeepSeek `deepseek-v4-flash`（`langchain-deepseek` 的 `ChatDeepSeek`，走 `DEEPSEEK_API_KEY`，已实测该 key 可用此模型）；嵌入模型使用阿里 DashScope `text-embedding-v4`（走 `DASHSCOPE_API_KEY`）。模型实例经工厂 + 配置创建（沿用智扫通 `model/factory.py` 模式），换模型只改配置。

参考项目为单一 OpenAI 兼容提供商（`OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL` 通用配置）。我们混用两家提供商：`deepseek-v4-flash` 性价比高且 key 现成可用；`text-embedding-v4` 中文检索质量好且已在旧项目验证。代价是双 key、双 SDK，配置面略宽；可逆性高（纯配置驱动），本 ADR 主要防止后人疑惑混用原因。
