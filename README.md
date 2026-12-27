# TravelMate · 智能旅行问答与规划

通过一个 FastAPI 对话接口完成旅行知识问答和多日行程规划。用户可以先问「杭州春秋季适合出游吗」，再携带对话历史要求规划行程。前端显示工具参数、结果摘要和预算表，便于复核费用来源。

| 旅行知识问答 | 行程预算与调用轨迹 |
| --- | --- |
| ![问答与检索轨迹](docs/demo/qa.png) | ![杭州三日游预算与工具记录](docs/demo/plan.png) |

上面两张截图回放 DeepSeek 的问答与规划结果，其中天气、景点、酒店来自内置样例。

### 高德 MCP 实测

真实模式下，DeepSeek 先切换到规划场景，再查询杭州天气，分别搜索西湖景点和酒店，最后调用本地预算工具。下图由网页回放实际接口响应。工具轨迹展示首日天气和部分地点名称。

![杭州天气、景点、住宿与预算工具调用](docs/demo/amap.png)

高德提供天气及地点信息。预算工具按城市日均参考费率估算，住宿费用不代表实时房价或可订房态。

## 实现

- [对话入口](backend/app/api/chat.py) 将调用方传入的 history 和本轮消息合并。每次调用从问答场景开始，[中间件](backend/app/agents/middleware.py) 在 fill_context_for_plan 执行后切换提示词，复用同一个 LangChain Agent。
- [知识检索](backend/app/services/vector_store.py) 将文档切分后写入 Chroma，检索前 3 个片段供模型总结。应用启动时会尝试加载知识库。
- [工具适配](backend/app/agents/tools.py) 区分旅行总预算 budget 和酒店单晚限价 nightly_budget。仅给出总预算时，酒店工具不传限价。模型给酒店工具传旧字段会触发校验错误。模型若把金额填进语法正确的错误字段，类型检查仍无法推断用户意图。
- 本地模式直接调用 Python 函数。高德模式通过 stdio 加载 MCP 服务端实际暴露的工具，具体名称和参数由服务端提供。

## 快速启动

使用 Python 3.12，在仓库根目录创建虚拟环境后执行以下命令。可将 `.env.example` 复制为本地 `.env`，也可直接设置环境变量。相对路径以项目根目录为准。

```bash
python -m pip install -r backend/requirements.txt
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 [网页](http://127.0.0.1:8000/) 或 [接口文档](http://127.0.0.1:8000/docs)。没有密钥也能运行健康检查和离线测试。对话需要 DEEPSEEK_API_KEY，真实知识检索需要 DASHSCOPE_API_KEY。默认 EXTERNAL_PROVIDER=mock。使用高德时设置 EXTERNAL_PROVIDER=amap 和有效的 AMAP_API_KEY，确保 uvx 可执行。

## 验证

在 backend 目录运行 `python -m pytest -o addopts= -q`。本次 133 项通过，2 条依赖弃用警告。用例包括历史消息、场景切换、缺失参数、MCP 连接失败、预算上限、页面输入输出区域及高德返回摘要。

以下命令分别访问已配置的外部服务，可能产生费用。每项都可单独运行。

| 命令 | 本次观察 |
| --- | --- |
| `python scripts/check_travel.py retrieval` | text-embedding-v4 对 5 份项目资料分出 46 个片段。在 10 个自拟问题上，首个片段所在文档均与预设目标相符。仅衡量来源命中，不评价生成答案。 |
| `python scripts/check_travel.py plan` | 杭州 3 日 1 人，总预算 2,000 元。酒店工具没有传入单晚限价，预算工具估算 1,770 元，回答合计与工具一致。 |
| `python scripts/check_travel.py amap` | MCP 发现 16 个工具。杭州天气返回 4 天预报。两次独立地点检索各返回 20 条，按类别和有效 ID、名称检查，景点匹配 19 条、住宿匹配 20 条。 |
| `python scripts/check_travel.py live` | 通过 FastAPI 调用 DeepSeek 和真实高德工具，验证天气、两次地点检索及预算轨迹，确认回答与工具合计均为 1,770 元。 |

`live` 模式只在本次测试中启用高德，要求 DEEPSEEK_API_KEY 和 AMAP_API_KEY。上述数字是固定输入下的一次实测记录，天气、地点排序和模型调用顺序可变。高德查询失败或无命中时，轨迹分别提示查询异常或未找到地点。

另一次带 history 的真实对话中，首轮调用 rag_summarize，次轮进入规划并调用场景、天气、景点、酒店及预算工具。网页的两个标签页各有独立交互，跨场景历史由接口调用方传递。

## 参考和其他运行方式

旅行规划场景参考 Hello-Agents 第十三章「智能旅行助手」。此处采用单 Agent、提示词切换和工具轨迹，并增加本地知识问答。运行环境见 [Dockerfile](Dockerfile) 和 [Compose 配置](docker-compose.yml)，技术选择见 [架构决策](docs/adr)。
