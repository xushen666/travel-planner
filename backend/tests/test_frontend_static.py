"""静态前端挂载契约测试（ticket 05）。

覆盖两类验收：
1. 后端静态挂载——frontend/ 目录存在时 GET / 与 /index.html 返回 200 HTML；
   目录不存在时跳过挂载并打 warning，根路径回落为 FastAPI 404；
2. 页面契约守卫（静态检查）——frontend/index.html 中 fetch 的 URL 与字段
   必须与 POST /api/chat 契约一致（message/history/answer/trace/scenario），
   防止前后端契约漂移。全部离线，不依赖密钥与外网。
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import PROJECT_ROOT, Settings
from app.main import create_app

FRONTEND_INDEX: Path = PROJECT_ROOT / "frontend" / "index.html"


class TestStaticMount:
    """静态挂载：目录存在 → 根路径与 /index.html 均返回 HTML 页面。"""

    def test_index_served_at_root(self) -> None:
        client = TestClient(create_app(Settings(_env_file=None)))
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "智旅通 TravelMate" in resp.text

    def test_index_html_served_explicitly(self) -> None:
        client = TestClient(create_app(Settings(_env_file=None)))
        resp = client.get("/index.html")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "智旅通 TravelMate" in resp.text

    def test_missing_frontend_dir_skips_mount_and_warns(
        self, caplog
    ) -> None:
        # 指向不存在的目录（tests/ 下，遵守沙箱"临时目录放项目内"约束）
        missing = Path(__file__).resolve().parent / ".no_frontend_dir_ticket05"
        settings = Settings(_env_file=None, frontend_dir=missing)
        with caplog.at_level(logging.WARNING, logger="travelmate"):
            app = create_app(settings)
        assert "跳过静态挂载" in "\n".join(caplog.messages)
        # 未挂载 → 根路径与未知路径一样由 FastAPI 返回 404 统一结构
        client = TestClient(app)
        resp = client.get("/")
        assert resp.status_code == 404
        assert resp.json() == {"detail": "Not Found"}


class TestPageContractGuard:
    """静态检查：页面 fetch 的 URL/字段与 POST /api/chat 契约一致。"""

    def test_page_fetch_url_and_fields_match_chat_api(self) -> None:
        html = FRONTEND_INDEX.read_text(encoding="utf-8")
        for token in (
            "/api/chat",        # 请求 URL（同源；file:// 直开时走本地后端地址）
            "message",          # 请求体字段
            "history",          # 请求体字段（多轮问答累积回传）
            "answer",           # 响应字段（回答文本）
            "trace",            # 响应字段（工具轨迹）
            "scenario",         # 响应字段（场景标识）
        ):
            assert token in html, f"页面缺少契约字段: {token}"

def test_budget_input_and_output_are_distinct():
    from pathlib import Path
    html = (Path(__file__).resolve().parents[2] / "frontend/index.html").read_text("utf-8")
    assert html.count('id="plan-budget"') == 1
    assert html.count('id="plan-budget-table"') == 1
    assert "$('plan-budget-table').innerHTML" in html
