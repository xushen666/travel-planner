"""智旅通 TravelMate 本地 mock MCP server（ticket 03，ADR-0002 离线模式）。

经官方 mcp 包的 FastMCP（stdio 传输）暴露 3 个工具：
- get_weather(city) -> 结构化中文文本（天气/温度/湿度/降水概率 + 区域差异）
- search_attractions(city) -> 3-5 个景点（名称/简介/门票/建议游玩时长/热度）
- recommend_hotels(city, budget=None) -> 2-3 家酒店（名称/星级/价格/位置/特点）

设计要点：
1. 工具函数本体是纯 Python 函数（无任何 MCP 依赖），可直接离线单测；
2. MCP 注册集中在 create_server()（工具名/参数形状与真实高德 server 对齐，
   是二者的替换边界，ticket 04 经 langchain-mcp-adapters 加载）；
3. 数据为 Mock 假数据，内容合理即可，但返回结构必须稳定。

启动（stdio）：python -m app.services.mock_mcp_server
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Mock 数据区：内容为假数据，结构与字段固定
# ---------------------------------------------------------------------------

# 天气：condition 天气现象 / low~high 温度区间 / humidity 湿度% / precip 降水概率% / regions 区域差异
_WEATHER: dict[str, dict[str, object]] = {
    "杭州": {
        "condition": "多云",
        "low": 18,
        "high": 30,
        "humidity": 65,
        "precip": 20,
        "regions": "西湖景区 22℃；市中心 24℃",
    },
    "北京": {
        "condition": "晴",
        "low": 15,
        "high": 28,
        "humidity": 40,
        "precip": 10,
        "regions": "故宫周边 26℃；郊区 20℃",
    },
    "上海": {
        "condition": "阴",
        "low": 20,
        "high": 29,
        "humidity": 75,
        "precip": 40,
        "regions": "外滩 23℃；浦东 25℃",
    },
    "成都": {
        "condition": "小雨",
        "low": 16,
        "high": 24,
        "humidity": 85,
        "precip": 70,
        "regions": "武侯祠 20℃；天府广场 22℃",
    },
    "广州": {
        "condition": "雷阵雨",
        "low": 24,
        "high": 33,
        "humidity": 80,
        "precip": 60,
        "regions": "珠江新城 28℃；白云山 25℃",
    },
}

# 景点：name 名称 / ticket 门票 / duration 建议游玩时长 / heat 热度 / intro 简介
_ATTRACTIONS: dict[str, list[dict[str, str]]] = {
    "杭州": [
        {
            "name": "西湖",
            "ticket": "免费",
            "duration": "4-6 小时",
            "heat": "★★★★★",
            "intro": "杭州最具代表性的自然景观，湖光山色与人文古迹交相辉映。",
        },
        {
            "name": "灵隐寺",
            "ticket": "门票 45 元",
            "duration": "2-3 小时",
            "heat": "★★★★☆",
            "intro": "千年古刹，飞来峰造像与禅意山林相得益彰。",
        },
        {
            "name": "西溪湿地",
            "ticket": "门票 80 元",
            "duration": "3-4 小时",
            "heat": "★★★★☆",
            "intro": "城市中的天然湿地公园，可乘船穿行芦苇荡。",
        },
        {
            "name": "千岛湖",
            "ticket": "门票 150 元",
            "duration": "半天至一天",
            "heat": "★★★★☆",
            "intro": "千岛竞秀的湖景胜地，适合乘船登岛游览。",
        },
        {
            "name": "雷峰塔",
            "ticket": "门票 40 元",
            "duration": "1-2 小时",
            "heat": "★★★☆☆",
            "intro": "白蛇传传说所在地，登塔可俯瞰西湖全景。",
        },
    ],
    "北京": [
        {
            "name": "故宫博物院",
            "ticket": "门票 60 元",
            "duration": "3-5 小时",
            "heat": "★★★★★",
            "intro": "明清两代皇家宫殿，世界现存规模最大的木结构古建筑群。",
        },
        {
            "name": "天坛公园",
            "ticket": "门票 15 元",
            "duration": "2-3 小时",
            "heat": "★★★★☆",
            "intro": "明清帝王祭天祈谷之所，祈年殿为经典地标。",
        },
        {
            "name": "颐和园",
            "ticket": "门票 30 元",
            "duration": "3-4 小时",
            "heat": "★★★★☆",
            "intro": "皇家园林典范，昆明湖与万寿山相映成趣。",
        },
        {
            "name": "八达岭长城",
            "ticket": "门票 40 元",
            "duration": "半天",
            "heat": "★★★★★",
            "intro": "明长城精华段，登高远眺群山连绵。",
        },
        {
            "name": "什刹海",
            "ticket": "免费",
            "duration": "2-3 小时",
            "heat": "★★★☆☆",
            "intro": "老北京风貌保存完好的历史文化街区。",
        },
    ],
}

# 兜底景点（未知城市）：保证结构稳定（3 个）
_DEFAULT_ATTRACTIONS: list[dict[str, str]] = [
    {
        "name": "城市中央公园",
        "ticket": "免费",
        "duration": "2-3 小时",
        "heat": "★★★★☆",
        "intro": "城市绿地与市民休闲的核心区域，适合散步与野餐。",
    },
    {
        "name": "市立历史博物馆",
        "ticket": "门票 30 元",
        "duration": "2 小时",
        "heat": "★★★☆☆",
        "intro": "陈列当地历史与民俗文物，了解城市沿革的好去处。",
    },
    {
        "name": "滨江观光绿道",
        "ticket": "免费",
        "duration": "1-2 小时",
        "heat": "★★★☆☆",
        "intro": "沿江而建的步道与骑行道，傍晚风景尤佳。",
    },
]

# 酒店：name 名称 / stars 星级 / price 每晚价格（元）/ location 位置 / features 特点
_HOTELS: dict[str, list[dict[str, object]]] = {
    "杭州": [
        {
            "name": "杭州西湖大饭店",
            "stars": "四星",
            "price": 480,
            "location": "湖滨商圈，步行至西湖约 5 分钟",
            "features": "湖景房视野佳，含早餐",
        },
        {
            "name": "悦享精品酒店",
            "stars": "三星",
            "price": 320,
            "location": "武林广场，地铁站旁",
            "features": "交通便利，服务细致",
        },
        {
            "name": "运河青年旅舍",
            "stars": "二星",
            "price": 150,
            "location": "拱墅区运河边",
            "features": "青旅氛围，性价比高",
        },
    ],
    "北京": [
        {
            "name": "北京王府井大饭店",
            "stars": "五星",
            "price": 680,
            "location": "王府井商圈，近故宫",
            "features": "地段优越，设施齐全",
        },
        {
            "name": "前门四合院客栈",
            "stars": "三星",
            "price": 420,
            "location": "前门大街，胡同深处",
            "features": "老北京院落体验",
        },
        {
            "name": "北京西站商务酒店",
            "stars": "二星",
            "price": 220,
            "location": "西站南广场",
            "features": "近高铁站，出行方便",
        },
    ],
}

# 兜底酒店（未知城市）：保证结构稳定（2 家）
_DEFAULT_HOTELS: list[dict[str, object]] = [
    {
        "name": "市中心商务酒店",
        "stars": "三星",
        "price": 280,
        "location": "市中心主干道旁",
        "features": "位置居中，配套完善",
    },
    {
        "name": "城际快捷酒店",
        "stars": "二星",
        "price": 160,
        "location": "火车站附近",
        "features": "性价比高，适合中转",
    },
]


# ---------------------------------------------------------------------------
# 工具函数本体（纯 Python 函数，可直接离线单测；docstring 即 MCP 工具描述）
# ---------------------------------------------------------------------------


def _validate_city(city: str) -> str:
    """校验城市名非空，返回去除首尾空白后的城市名。"""
    if not city or not city.strip():
        raise ValueError("城市不能为空")
    return city.strip()


def _default_weather(city: str) -> dict[str, object]:
    """未知城市的兜底天气（确定性假数据）。"""
    return {
        "condition": "多云",
        "low": 20,
        "high": 28,
        "humidity": 60,
        "precip": 30,
        "regions": f"{city}市区 24℃",
    }


def get_weather(city: str) -> str:
    """查询指定城市的当前天气与近期天气概况。

    返回结构化中文文本：天气现象、温度区间、湿度、降水概率以及市内区域差异。
    """
    city = _validate_city(city)
    data = _WEATHER.get(city) or _default_weather(city)
    return "\n".join(
        [
            f"【天气】{city}",
            f"天气：{data['condition']}",
            f"温度：{data['low']}~{data['high']}℃",
            f"湿度：{data['humidity']}%",
            f"降水概率：{data['precip']}%",
            f"区域差异：{data['regions']}",
        ]
    )


def search_attractions(city: str) -> str:
    """查询指定城市的推荐景点列表。

    返回 3-5 个景点的结构化中文文本：名称、简介、门票、建议游玩时长与热度。
    """
    city = _validate_city(city)
    items = _ATTRACTIONS.get(city, _DEFAULT_ATTRACTIONS)
    lines = [f"【景点推荐】{city}"]
    for index, item in enumerate(items, start=1):
        lines.append(
            f"{index}. {item['name']}｜{item['ticket']}｜建议游玩 {item['duration']}｜热度 {item['heat']}"
        )
        lines.append(f"   简介：{item['intro']}")
    return "\n".join(lines)


def recommend_hotels(city: str, budget: float | None = None) -> str:
    """查询指定城市的推荐酒店。

    返回 2-3 家酒店的结构化中文文本：名称、星级、参考价格、位置与特点；
    可选参数 budget 为每晚预算上限（元），超出预算的酒店会被过滤，
    全部超出时仅保留最低价并给出提示。
    """
    city = _validate_city(city)
    if budget is not None and budget < 0:
        raise ValueError(f"预算不能为负数，收到 {budget}")

    items = _HOTELS.get(city, _DEFAULT_HOTELS)
    lines = [f"【酒店推荐】{city}"]

    if budget is None:
        selected: list[dict[str, object]] = items
        hint: str | None = None
    else:
        within = [hotel for hotel in items if hotel["price"] <= budget]
        if within:
            selected = within
            hint = f"预算提示：按每晚 {int(budget)} 元筛选，保留 {len(within)} 家"
        else:
            cheapest = min(items, key=lambda hotel: hotel["price"])
            selected = [cheapest]
            hint = f"预算提示：所选酒店均超出每晚 {int(budget)} 元，已保留最低价"

    for index, hotel in enumerate(selected, start=1):
        lines.append(
            f"{index}. {hotel['name']}｜{hotel['stars']}｜约 {hotel['price']} 元/晚"
        )
        lines.append(f"   位置：{hotel['location']}")
        lines.append(f"   特点：{hotel['features']}")
    if hint is not None:
        lines.append(hint)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# MCP 注册（与工具函数本体分离：注册只在这里发生）
# ---------------------------------------------------------------------------


def create_server() -> FastMCP:
    """创建 mock MCP server 实例并注册 3 个工具。

    工具名与参数形状固定（get_weather/search_attractions/recommend_hotels），
    与真实高德 server 的替换边界一致（ADR-0002），供 ticket 04 复用。
    """
    server = FastMCP("travelmate-mock")
    server.tool()(get_weather)
    server.tool()(search_attractions)
    server.tool()(recommend_hotels)
    return server


if __name__ == "__main__":
    # stdio 启动入口：python -m app.services.mock_mcp_server
    create_server().run(transport="stdio")
