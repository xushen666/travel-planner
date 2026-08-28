"""ticket 06 真实冒烟：对运行中的服务做端到端问答 + 规划（真实模型）。

运行方式（在 backend/ 目录下，先确保服务已启动）：
    & "<venv python>" scripts/smoke_real.py

前置条件：
- 服务已启动（如：uvicorn app.main:app --host 127.0.0.1 --port 8011）；
- travel-agent/.env 已配置 DEEPSEEK_API_KEY / DASHSCOPE_API_KEY
  （问答场景依赖知识库入库，规划场景依赖聊天模型 + mock 工具）；
- amap 真实模式需 AMAP_API_KEY + EXTERNAL_PROVIDER=amap，
  缺 key 时本脚本按配置如实记录"待人工验证"，不阻塞其余验收。

验收断言（ticket 06）：
- POST /api/chat 问答一次 → answer 非空、scenario=qa；
- POST /api/chat 规划一次 → answer 含行程内容、trace 非空、scenario=plan；
- 记录：模型名、每请求耗时、trace 工具数、回答长度、观察
  （如规划是否含预算明细表 Markdown）。

说明：本脚本不含任何密钥；模型名取自配置（非密钥字段）。
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# 允许从 backend/ 目录直接运行（app 包位于 backend 根下）
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings  # noqa: E402

# 服务地址：可用环境变量 SMOKE_BASE_URL 覆盖（默认本机 8011）
BASE_URL = "http://127.0.0.1:8011"

# 验收问题（与 ticket 06 描述一致）
QA_MESSAGE = "去杭州旅行需要办签证吗？"
PLAN_MESSAGE = "帮我规划杭州3日游，预算2000，喜欢历史文化"


def post_chat(message: str) -> tuple[float, dict[str, Any]]:
    """POST /api/chat（urllib），返回 (耗时秒, 响应 JSON)。"""
    payload = json.dumps({"message": message}).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise AssertionError(f"/api/chat 返回 HTTP {exc.code}: {detail}") from exc
    elapsed = time.perf_counter() - started
    return elapsed, body


def assert_qa(body: dict[str, Any]) -> None:
    """问答验收：answer 非空、scenario=qa。"""
    assert body.get("answer"), "问答回答为空"
    assert body.get("scenario") == "qa", f"问答场景应为 qa，实际 {body.get('scenario')!r}"


def assert_plan(body: dict[str, Any]) -> None:
    """规划验收：answer 含行程内容、trace 非空、scenario=plan。"""
    answer = body.get("answer", "")
    assert answer, "规划回答为空"
    assert body.get("scenario") == "plan", f"规划场景应为 plan，实际 {body.get('scenario')!r}"
    trace = body.get("trace") or []
    assert trace, "规划工具轨迹为空（应至少调用 fill_context_for_plan 等工具）"
    # 行程内容弱断言：包含"天/预算/行程"等行程要素（LLM 输出结构允许变化）
    itinerary_markers = ("天", "预算", "行程", "日游")
    assert any(marker in answer for marker in itinerary_markers), (
        "规划回答疑似不含行程内容（无 天/预算/行程/日游 等关键词）"
    )


def format_trace_names(trace: list[dict[str, Any]]) -> list[str]:
    """工具轨迹工具名列表（用于记录）。"""
    return [item.get("name", "") for item in trace]


def main() -> None:
    settings = Settings()
    print("=" * 64)
    print("智旅通 TravelMate 真实冒烟（ticket 06）")
    print(f"服务地址 : {BASE_URL}")
    print(f"聊天模型 : {settings.chat_model_name}（ChatDeepSeek / DEEPSEEK_API_KEY）")
    print(f"嵌入模型 : {settings.embedding_model_name}（DashScope / DASHSCOPE_API_KEY）")
    print(f"外部能力 : {settings.external_provider}（amap 真实模式需 AMAP_API_KEY）")
    print("=" * 64)

    # ---- 0) 健康检查 ----
    with urllib.request.urlopen(f"{BASE_URL}/health", timeout=10) as resp:
        health = json.loads(resp.read().decode("utf-8"))
    print(f"\n[0] GET /health -> {health}")

    # ---- 1) 问答 ----
    print(f"\n[1] 问答: {QA_MESSAGE!r}")
    qa_elapsed, qa_body = post_chat(QA_MESSAGE)
    assert_qa(qa_body)
    qa_trace = qa_body.get("trace") or []
    qa_answer = qa_body.get("answer", "")
    print(f"    scenario = {qa_body.get('scenario')}")
    print(f"    trace    = {format_trace_names(qa_trace)}")
    print(f"    耗时     = {qa_elapsed:.2f}s | 回答长度 = {len(qa_answer)} 字符")
    print(f"    回答前 80 字: {qa_answer[:80]!r}")

    # ---- 2) 规划 ----
    print(f"\n[2] 规划: {PLAN_MESSAGE!r}")
    plan_elapsed, plan_body = post_chat(PLAN_MESSAGE)
    assert_plan(plan_body)
    plan_trace = plan_body.get("trace") or []
    plan_answer = plan_body.get("answer", "")
    print(f"    scenario = {plan_body.get('scenario')}")
    print(f"    trace    = {format_trace_names(plan_trace)}")
    print(f"    耗时     = {plan_elapsed:.2f}s | 回答长度 = {len(plan_answer)} 字符")
    print(f"    回答前 80 字: {plan_answer[:80]!r}")
    print(f"    含预算明细表(Markdown 表格): {'|' in plan_answer}")
    # 观察：是否出现"预算/合计"等预算要素
    print(f"    含预算要素(预算/合计/分项): {any(k in plan_answer for k in ('预算', '合计', '门票'))}")

    print("\n" + "=" * 64)
    print("真实冒烟通过：问答（scenario=qa）+ 规划（scenario=plan，trace 非空）端到端可用。")
    print("=" * 64)


if __name__ == "__main__":
    main()
