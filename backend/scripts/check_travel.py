import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["ANONYMIZED_TELEMETRY"] = "False"
from app.config import Settings
from app.agents.tools import close_mcp_clients, load_mcp_tools_async
from app.services.vector_store import VectorStoreService

# 每个问题标注一个目标文件，命中仅表示取回来源。
CASES = [
    ("首都机场到市区有轨道交通吗", "北京经典景点与行程"),
    ("北京什么时候气温适宜", "北京经典景点与行程"),
    ("旅行保险应覆盖哪些风险", "旅行安全与健康"),
    ("慢性病患者出国如何准备药品", "旅行安全与健康"),
    ("杭州去西湖坐几号线", "杭州3日游攻略"),
    ("杭州春秋季适合游玩吗", "杭州3日游攻略"),
    ("申请签证需要几页空白护照页", "签证办理指南"),
    ("旅游和商务签证如何选择", "签证办理指南"),
    ("出行前要备份哪些证件", "行李清单与出行准备"),
    ("如何准备境外信用卡和现金", "行李清单与出行准备"),
]


def unpack(value):
    """兼容 MCP 文本块和 JSON 字符串，拦截传输成功但业务失败的结果。"""
    if isinstance(value, list):
        value = value[0]["text"]
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict) or "error" in value:
        raise ValueError("MCP business error")
    return value


async def amap():
    config = Settings(external_provider="amap")
    if not config.amap_api_key:
        raise ValueError("AMAP_API_KEY required")
    try:
        tools = {tool.name: tool for tool in await load_mcp_tools_async(config)}
        print("MCP tools count", len(tools))
        weather = unpack(await tools["maps_weather"].ainvoke({"city": "330100"}))
        forecasts = weather.get("forecasts", [])
        if "杭州" not in weather.get("city", "") or not forecasts or not forecasts[0].get("dayweather"):
            raise ValueError("Hangzhou weather fields missing")
        print("Hangzhou weather verified", len(forecasts), "forecast days")
        for query, prefix in [("西湖风景名胜区", "11"), ("西湖酒店", "10")]:
            result = unpack(await tools["maps_text_search"].ainvoke(
                {"keywords": query, "city": "杭州", "citylimit": "true"}
            ))
            pois = result.get("pois", [])
            hits = [p for p in pois if str(p.get("typecode", "")).startswith(prefix)
                    and p.get("id") and p.get("name")]
            print("ok: POI", query, "matched", len(hits), "of", len(pois))
            if not hits:
                raise ValueError("POI category missing")
    finally:
        await close_mcp_clients()


def live(root):
    """经应用的真实 HTTP 路由驱动高德工具与 DeepSeek。"""
    from app.main import create_app
    from fastapi.testclient import TestClient

    config = Settings(external_provider="amap", vectorstore_dir=root / "live",
                      knowledge_md5_file=root / "live.txt", log_dir=root / "logs",
                      dashscope_api_key=None)
    if not config.amap_api_key or not config.deepseek_api_key:
        raise ValueError("AMAP and DeepSeek credentials required")
    prompt = (
        "规划杭州三日游，1人总预算2000元。先进入规划场景，查杭州天气（330100），"
        "再分别用高德关键词搜索杭州西湖风景名胜区和西湖酒店。各引用一个搜索到的地点全名，"
        "使用预算工具列明费用。房价未知时注明待确认，住宿费按日均预算估算。"
    )
    with TestClient(create_app(config)) as client:
        res = client.post("/api/chat", json={"message": prompt})
        res.raise_for_status()
        data = res.json()
    if any(key in json.dumps(data, ensure_ascii=False) for key in config.secret_values()):
        raise ValueError("sensitive response")
    trace = data["trace"]
    print("scenario", data["scenario"], [t["name"] for t in trace])
    answer = data["answer"].replace(",", "")
    searches = [t for t in trace if t["name"] == "maps_text_search" and "个地点" in t["result"]]
    checks = {
        "plan": data["scenario"] == "plan",
        "weather": any(t["name"] == "maps_weather" and "天预报" in t["result"] and "杭州" in t["result"] for t in trace),
        "sight": any("西湖" in t["args"].get("keywords", "") and
                     "酒店" not in t["args"]["keywords"] for t in searches),
        "hotel": any("酒店" in t["args"].get("keywords", "") for t in searches),
        "estimate": any(t["name"] == "estimate_budget" and t["args"].get("budget") == 2000
                        and "1770" in t["result"].replace(",", "") for t in trace),
        "answer": all(word in answer for word in ("1770", "西湖", "酒店")),
        "no_mock": all(t["name"] not in {"recommend_hotels", "get_weather", "search_attractions"}
                       for t in trace),
    }
    print("ok: checks", checks)
    if not all(checks.values()):
        raise ValueError("live checks failed")
    return data


def measure(root):
    config = Settings(vectorstore_dir=root / "db", knowledge_md5_file=root / "md5.txt")
    store = VectorStoreService(config)
    try:
        summary = store.ingest_directory()
        print("chunks ingestion", summary["counts"])
        if summary["counts"]["loaded"] != 5:
            raise RuntimeError("expected all five source documents")
        ranks = []
        for query, expected in CASES:
            files = [Path(doc.metadata["source"]).stem for doc in store.search(query, k=3)]
            ranks.append(files.index(expected) + 1 if expected in files else 0)
        print("chunks", store.count(), "ranks", ranks, "top1", ranks.count(1),
              "top3", sum(bool(r) for r in ranks), "total", len(CASES))
    finally:
        store.close()


def plan(root):
    from app.main import create_app
    from fastapi.testclient import TestClient
    config = Settings(external_provider="mock", vectorstore_dir=root / "chat",
                      knowledge_md5_file=root / "chat.txt", log_dir=root / "logs")
    with TestClient(create_app(config)) as client:
        res = client.post("/api/chat", json={"message": "杭州三日游，一人，总预算2000元，喜欢历史文化。请查酒店并用预算工具列出费用。"})
        res.raise_for_status()
        data = res.json()
        trace = {item["name"]: item for item in data["trace"]}
        print("scenario", data["scenario"], "tools", list(trace))
        assert data["scenario"] == "plan"
        args = trace["recommend_hotels"]["args"]
        assert args.get("nightly_budget") is None and "budget" not in args
        estimate = trace["estimate_budget"]
        assert estimate["args"]["budget"] == 2000
        for value in (estimate["result"], data["answer"]):
            assert "1770" in value.replace(",", "")
        print("Trip 2000, no nightly filter, estimated 1770 verified")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    failed = []
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for name in sys.argv[1:] or ("amap", "retrieval", "plan"):
            try:
                if name == "amap":
                    asyncio.run(asyncio.wait_for(amap(), 120))
                else:
                    {"retrieval": measure, "plan": plan, "live": live}[name](Path(tmp).resolve())
            except Exception as exc:
                print(name, type(exc).__name__)
                failed.append(name)
    sys.exit(bool(failed))
