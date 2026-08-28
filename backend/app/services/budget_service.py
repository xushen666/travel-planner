"""智旅通 TravelMate 预算服务（ticket 03）。

纯逻辑预算估算：按城市基准单价（每人每天）计算 门票/交通/住宿/餐饮 四个分项，
求和得合计；预算优先时按常规比例压缩分项，使合计恰好等于预算整数元，
并给出面向用户的提示。无 IO、无密钥、可离线单测。

基准单价表（人民币元/人/天）是公开契约：测试用手工计算的期望值依赖此表。
估算口径：分项 = 基准单价 × 天数 × 人数（住宿为按人分摊的房费）。
"""

from __future__ import annotations

from dataclasses import dataclass


class BudgetError(ValueError):
    """预算估算入参非法（业务异常）。

    与通用 ValueError 区分，便于上层按业务异常统一处理与展示。
    """


@dataclass(frozen=True)
class BudgetEstimate:
    """一次预算估算结果（人民币，整数元）。

    属性:
        city: 目的地城市
        days: 行程天数
        travelers: 出行人数
        tickets: 门票分项（元）
        transport: 交通分项（元）
        lodging: 住宿分项（元）
        food: 餐饮分项（元）
        total: 合计（元）
        budget: 请求的预算（元）；None 表示未指定
        hint: 面向用户的提示文案（预算充足/不足/未指定）
    """

    city: str
    days: int
    travelers: int
    tickets: int
    transport: int
    lodging: int
    food: int
    total: int
    budget: float | None = None
    hint: str = ""


# 城市基准单价（每人每天，人民币元）：(门票, 交通, 住宿, 餐饮)
CITY_DAILY_PROFILES: dict[str, tuple[int, int, int, int]] = {
    "杭州": (80, 60, 300, 150),
    "北京": (100, 80, 350, 180),
    "上海": (90, 70, 380, 200),
    "成都": (70, 50, 260, 130),
    "西安": (70, 50, 240, 120),
    "广州": (85, 60, 320, 170),
}

# 未收录城市的兜底基准（每人每天）
DEFAULT_DAILY_PROFILE: tuple[int, int, int, int] = (60, 50, 250, 120)


def estimate(
    city: str,
    days: int,
    budget: float | None = None,
    travelers: int = 1,
) -> BudgetEstimate:
    """估算行程预算（纯函数）。

    分项 = 城市基准单价（每人每天）× 天数 × 人数；合计 = 分项之和。
    预算优先：当 budget 非 None 且小于自然合计时，按自然分项的比例压缩，
    使合计恰好等于预算（整数元），并返回"预算有限"提示；预算充足时保留
    自然估算并返回"预算充足"提示；未指定预算返回"未指定"提示。

    异常:
        BudgetError: 城市为空 / days<=0 / travelers<=0 / budget<0
    """
    city = _validate_city(city)
    if days <= 0:
        raise BudgetError(f"天数必须为正整数，收到 {days}")
    if travelers <= 0:
        raise BudgetError(f"出行人数必须为正整数，收到 {travelers}")
    if budget is not None and budget < 0:
        raise BudgetError(f"预算不能为负数，收到 {budget}")

    daily = CITY_DAILY_PROFILES.get(city, DEFAULT_DAILY_PROFILE)
    multiplier = days * travelers
    natural = tuple(item * multiplier for item in daily)
    natural_total = sum(natural)

    if budget is None or budget >= natural_total:
        hint = (
            "未指定预算，按常规标准估算"
            if budget is None
            else "预算充足，按常规标准估算"
        )
        return BudgetEstimate(
            city=city,
            days=days,
            travelers=travelers,
            tickets=natural[0],
            transport=natural[1],
            lodging=natural[2],
            food=natural[3],
            total=natural_total,
            budget=budget,
            hint=hint,
        )

    # 预算不足：按自然分项比例压缩（最大余数法），保证合计恰等于预算整数元
    budget_int = int(budget)  # 预算小数按整数元处理（截断）
    scaled = [budget_int * item // natural_total for item in natural]
    remainder = budget_int - sum(scaled)
    # 按小数部分从大到小依次补 1，直至余数归零
    order = sorted(
        range(4),
        key=lambda i: (budget_int * natural[i] / natural_total) - scaled[i],
        reverse=True,
    )
    for i in order:
        if remainder <= 0:
            break
        scaled[i] += 1
        remainder -= 1

    return BudgetEstimate(
        city=city,
        days=days,
        travelers=travelers,
        tickets=scaled[0],
        transport=scaled[1],
        lodging=scaled[2],
        food=scaled[3],
        total=budget_int,
        budget=budget,
        hint="预算有限，已按常规比例压缩至预算总额",
    )


def _validate_city(city: str) -> str:
    """校验城市名非空，返回去除首尾空白后的城市名。"""
    if not city or not city.strip():
        raise BudgetError("城市不能为空")
    return city.strip()
