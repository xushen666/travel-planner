"""外部能力层契约测试（ticket 03 缝合点：预算服务 + mock MCP）。

预算期望值来自独立来源：分项基准单价（每人每天）为公开契约（见
budget_service 模块 docstring），测试里手工计算 期望 = 单价 × 天数 × 人数；
mock 工具函数直接调用纯函数本体（不经过 MCP 传输）；
MCP 注册断言 FastMCP 实例工具列表。

全部离线、无密钥、无外网；配置不涉及 Settings/.env。
"""

import re

import pytest

from app.services.budget_service import BudgetError, BudgetEstimate, estimate
from app.services.mock_mcp_server import (
    create_server,
    get_weather,
    recommend_hotels,
    search_attractions,
)

# ---------------------------------------------------------------------------
# 预算服务（backend/app/services/budget_service.py）
# ---------------------------------------------------------------------------
# 契约基准（每人每天，人民币元）：杭州 (门票 80 / 交通 60 / 住宿 300 / 餐饮 150)
# 手工期望：杭州 2 天 1 人 → 160 / 120 / 600 / 300，合计 1180。


class TestBudgetNormal:
    """正常值：期望值手工计算（基准单价 × 天数 × 人数）。"""

    def test_hangzhou_2days_1traveler_exact_values(self) -> None:
        e = estimate("杭州", days=2)
        assert isinstance(e, BudgetEstimate)
        assert e.city == "杭州"
        assert e.days == 2
        assert e.travelers == 1
        assert e.tickets == 160
        assert e.transport == 120
        assert e.lodging == 600
        assert e.food == 300
        assert e.total == 1180

    def test_hangzhou_3days_2travelers_scales_linearly(self) -> None:
        # 80*3*2 / 60*3*2 / 300*3*2 / 150*3*2
        e = estimate("杭州", days=3, travelers=2)
        assert (e.tickets, e.transport, e.lodging, e.food) == (480, 360, 1800, 900)
        assert e.total == 3540

    def test_beijing_1day_1traveler(self) -> None:
        # 北京基准：门票 100 / 交通 80 / 住宿 350 / 餐饮 180
        e = estimate("北京", days=1)
        assert (e.tickets, e.transport, e.lodging, e.food) == (100, 80, 350, 180)
        assert e.total == 710

    def test_unknown_city_falls_back_to_default_profile(self) -> None:
        # 未知城市用默认基准（60 / 50 / 250 / 120），合计 480
        e = estimate("火星", days=1)
        assert (e.tickets, e.transport, e.lodging, e.food) == (60, 50, 250, 120)
        assert e.total == 480

    def test_all_amounts_are_integer_yuan(self) -> None:
        e = estimate("杭州", days=2, travelers=2, budget=2000.0)
        for value in (e.tickets, e.transport, e.lodging, e.food, e.total):
            assert isinstance(value, int)
        assert e.total == e.tickets + e.transport + e.lodging + e.food

    def test_no_budget_uses_natural_estimate_with_hint(self) -> None:
        e = estimate("杭州", days=2)
        assert e.budget is None
        assert "未指定预算" in e.hint


class TestBudgetWithBudget:
    """预算优先：充足时不压缩；不足时按比例压缩并给出提示。"""

    def test_budget_ample_keeps_natural_items(self) -> None:
        e = estimate("杭州", days=2, budget=2000)
        assert (e.tickets, e.transport, e.lodging, e.food) == (160, 120, 600, 300)
        assert e.total == 1180
        assert "预算充足" in e.hint

    def test_budget_equal_to_natural_total_keeps_items(self) -> None:
        e = estimate("杭州", days=2, budget=1180)
        assert e.total == 1180
        assert (e.tickets, e.transport, e.lodging, e.food) == (160, 120, 600, 300)
        assert "预算充足" in e.hint

    def test_budget_compressed_exact_split(self) -> None:
        # 预算 590 = 1180 / 2：按比例压缩得到精确整数 80 / 60 / 300 / 150
        e = estimate("杭州", days=2, budget=590)
        assert (e.tickets, e.transport, e.lodging, e.food) == (80, 60, 300, 150)
        assert e.total == 590
        assert "压缩" in e.hint

    def test_budget_compressed_total_always_equals_budget(self) -> None:
        # 非整除预算：只断言不变式（合计恒等于预算、分项非负整数）
        for budget in (999, 1001, 777):
            e = estimate("杭州", days=2, budget=budget)
            assert e.total == budget
            assert sum((e.tickets, e.transport, e.lodging, e.food)) == budget
            assert min(e.tickets, e.transport, e.lodging, e.food) >= 0
            assert "压缩" in e.hint

    def test_budget_fractional_truncated_to_integer_yuan(self) -> None:
        # 预算小数按整数元处理（截断）
        e = estimate("杭州", days=2, budget=999.9)
        assert e.total == 999

    def test_zero_budget_is_allowed_and_compressed(self) -> None:
        e = estimate("杭州", days=2, budget=0)
        assert e.total == 0
        assert (e.tickets, e.transport, e.lodging, e.food) == (0, 0, 0, 0)


class TestBudgetErrors:
    """边界与异常分支：非法入参抛业务异常（BudgetError）。"""

    def test_days_zero_raises(self) -> None:
        with pytest.raises(BudgetError, match="天数"):
            estimate("杭州", days=0)

    def test_days_negative_raises(self) -> None:
        with pytest.raises(BudgetError, match="天数"):
            estimate("杭州", days=-2)

    def test_travelers_zero_raises(self) -> None:
        with pytest.raises(BudgetError, match="人数"):
            estimate("杭州", days=2, travelers=0)

    def test_travelers_negative_raises(self) -> None:
        with pytest.raises(BudgetError, match="人数"):
            estimate("杭州", days=2, travelers=-1)

    def test_negative_budget_raises(self) -> None:
        with pytest.raises(BudgetError, match="预算"):
            estimate("杭州", days=2, budget=-100)

    def test_empty_city_raises(self) -> None:
        with pytest.raises(BudgetError, match="城市"):
            estimate("", days=2)

    def test_blank_city_raises(self) -> None:
        with pytest.raises(BudgetError, match="城市"):
            estimate("   ", days=2)


# ---------------------------------------------------------------------------
# mock 工具函数本体（直接调用，不经过 MCP 传输）
# ---------------------------------------------------------------------------


class TestGetWeatherFunction:
    """get_weather(city) -> 结构化中文文本：天气/温度/湿度/降水概率 + 区域差异。"""

    def test_hangzhou_structure(self) -> None:
        text = get_weather("杭州")
        lines = text.strip().splitlines()
        assert lines[0] == "【天气】杭州"
        for marker in ("天气：", "温度：", "湿度：", "降水概率：", "区域差异："):
            assert any(marker in line for line in lines), f"缺少标记 {marker}"

    def test_humidity_and_precip_are_percentages(self) -> None:
        text = get_weather("北京")
        humidity = re.search(r"湿度：(\d+)%", text)
        precip = re.search(r"降水概率：(\d+)%", text)
        assert humidity and 0 <= int(humidity.group(1)) <= 100
        assert precip and 0 <= int(precip.group(1)) <= 100

    def test_unknown_city_still_structured_and_contains_city(self) -> None:
        text = get_weather("火星")
        assert "【天气】火星" in text
        assert "温度：" in text and "湿度：" in text

    def test_empty_city_raises(self) -> None:
        with pytest.raises(ValueError, match="城市"):
            get_weather("")


class TestSearchAttractionsFunction:
    """search_attractions(city) -> 3-5 个景点：名称/简介/门票/时长/热度。"""

    def test_hangzhou_returns_3_to_5_attractions(self) -> None:
        text = search_attractions("杭州")
        assert "【景点推荐】杭州" in text
        items = re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE)
        assert 3 <= len(items) <= 5

    def test_each_attraction_has_all_fields(self) -> None:
        text = search_attractions("杭州")
        for line in re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE):
            # 名称｜门票｜建议游玩 X｜热度 X
            assert "｜" in line
            assert "建议游玩" in line
            assert "热度" in line
            assert ("免费" in line) or ("元" in line)
        # 每个景点都有简介行
        assert text.count("简介：") >= 3

    def test_unknown_city_returns_three_generic_attractions(self) -> None:
        text = search_attractions("火星")
        items = re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE)
        assert len(items) == 3

    def test_empty_city_raises(self) -> None:
        with pytest.raises(ValueError, match="城市"):
            search_attractions("")


class TestRecommendHotelsFunction:
    """recommend_hotels(city, budget=None) -> 2-3 家酒店：名称/星级/价格/位置/特点。"""

    def test_hangzhou_returns_2_to_3_hotels_with_fields(self) -> None:
        text = recommend_hotels("杭州")
        assert "【酒店推荐】杭州" in text
        items = re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE)
        assert 2 <= len(items) <= 3
        for line in items:
            assert "｜" in line
            assert "元/晚" in line
        assert text.count("位置：") == len(items)
        assert text.count("特点：") == len(items)

    def test_budget_filters_hotels_and_adds_hint(self) -> None:
        # 杭州酒店价格：480 / 320 / 150；预算 300 → 仅剩 150 的那家
        text = recommend_hotels("杭州", budget=300)
        assert "运河青年旅舍" in text
        assert "西湖大饭店" not in text
        items = re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE)
        assert len(items) == 1
        assert "预算提示" in text

    def test_budget_above_all_prices_keeps_all(self) -> None:
        text = recommend_hotels("杭州", budget=500)
        items = re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE)
        assert len(items) == 3
        assert "预算提示" in text

    def test_budget_below_all_prices_keeps_cheapest_with_note(self) -> None:
        text = recommend_hotels("杭州", budget=100)
        assert "最低价" in text
        items = re.findall(r"^\d+\. .+$", text, flags=re.MULTILINE)
        assert len(items) == 1

    def test_no_budget_has_no_budget_hint(self) -> None:
        text = recommend_hotels("杭州")
        assert "预算提示" not in text

    def test_negative_budget_raises(self) -> None:
        with pytest.raises(ValueError, match="预算"):
            recommend_hotels("杭州", budget=-1)

    def test_empty_city_raises(self) -> None:
        with pytest.raises(ValueError, match="城市"):
            recommend_hotels("")


# ---------------------------------------------------------------------------
# MCP 注册：FastMCP 实例工具列表契约（供 ticket 04 复用）
# ---------------------------------------------------------------------------


class TestMockMcpRegistration:
    """create_server() 暴露 3 个工具，名称固定、描述非空、参数形状固定。"""

    @staticmethod
    def _tools() -> list:
        import asyncio

        return asyncio.run(create_server().list_tools())

    def test_lists_three_tools_with_expected_names(self) -> None:
        names = {t.name for t in self._tools()}
        assert names == {"get_weather", "search_attractions", "recommend_hotels"}

    def test_all_tools_have_nonempty_descriptions(self) -> None:
        for tool in self._tools():
            assert tool.description.strip(), f"{tool.name} 描述为空"

    def test_city_is_required_parameter_for_all_tools(self) -> None:
        for tool in self._tools():
            props = tool.inputSchema.get("properties", {})
            required = tool.inputSchema.get("required", [])
            assert "city" in props
            assert "city" in required

    def test_recommend_hotels_budget_is_optional(self) -> None:
        by_name = {t.name: t for t in self._tools()}
        schema = by_name["recommend_hotels"].inputSchema
        assert "budget" in schema.get("properties", {})
        assert "budget" not in schema.get("required", [])

    def test_call_tool_dispatches_get_weather_in_process(self) -> None:
        # 进程内验证 MCP 工具分发链路（mcp==1.29.1：call_tool 返回
        # (content_blocks, structured_output)，取文本块）；
        # stdio 管道冒烟因沙箱禁止命名管道无法在本会话执行（见 Answer）。
        import asyncio

        result = asyncio.run(
            create_server().call_tool("get_weather", {"city": "杭州"})
        )
        blocks = result[0]
        text = "\n".join(block.text for block in blocks if hasattr(block, "text"))
        assert "【天气】杭州" in text
        assert "湿度：" in text
