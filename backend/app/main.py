"""智旅通 TravelMate FastAPI 应用（ticket 01 + ticket 02 + ticket 05）。

应用工厂 create_app()：挂载 /health、知识库与对话路由、注册全局异常
处理器、提供 lifespan（启动自动入库钩子，ticket 02 落地）；
ticket 05 起静态挂载 frontend/ 单页前端（目录可配置，存在才挂载），
并放开本地 CORS 支持 file:// 直开前端调试。
模块级 `app = create_app()` 供 `uvicorn app.main:app` 引用。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Mapping
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Match, Mount

from app.api import api_router
from app.agents.tools import close_mcp_clients
from app.config import Settings
from app.logging_conf import logger, setup_logging
from app.services.model_factory import MissingApiKeyError
from app.services.vector_store import VectorStoreService


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期：启动时配置日志并自动入库知识库，退出时释放 MCP 客户端。

    注：LangChain Agent 实例（模型工厂 + 工具适配层 + 中间件）不在此创建，
    而是在首个 POST /api/chat 请求时按配置懒加载并缓存到 app.state.agent
    （见 app/api/chat.py 的 _get_agent）——缺密钥时降级为 503 可读错误，
    避免启动阶段因密钥缺失而崩溃（ticket 04 设计）。
    """
    settings: Settings = app.state.settings
    setup_logging(
        settings.log_dir,
        settings.log_level,
        secrets=settings.secret_values(),
    )
    logger.info(
        "智旅通 TravelMate 启动: version=%s provider=%s",
        settings.app_version,
        settings.external_provider,
    )
    warn_missing_keys(settings)
    ingest_knowledge_base_on_startup(app, settings)
    yield
    # review P0-2：关闭钩子——释放 amap 模式创建的 MultiServerMCPClient
    # （stdio 子进程），避免应用退出时子进程泄漏
    await close_mcp_clients()
    logger.info("智旅通 TravelMate 停止")


def ingest_knowledge_base_on_startup(app: FastAPI, settings: Settings) -> None:
    """启动自动入库（ticket 02）：缺嵌入密钥时告警跳过，不得崩溃。

    抽取为独立函数便于冒烟与测试直接验证入库行为：
    - 缺 DASHSCOPE_API_KEY → warning 并跳过（应用照常启动）；
    - 入库结果以 info 日志输出（loaded/skipped/failed 计数）；
    - 入库状态写入 app.state.kb_status（review P1-1，spec L41：
      /health 返回 kb 状态；缺 key 时 detail=missing_key）。
    """
    try:
        store = VectorStoreService(settings)
    except MissingApiKeyError as exc:
        logger.warning("跳过启动自动入库: %s", exc)
        app.state.kb_status = {"loaded": False, "docs": 0, "detail": "missing_key"}
        return
    result = store.ingest_directory()
    app.state.vector_store = store
    app.state.kb_status = {
        "loaded": True,
        "docs": store.count(),
        "detail": "ingested",
    }
    logger.info(
        "知识库入库完成: collection=%s loaded=%d skipped=%d failed=%d",
        result["collection"],
        result["counts"]["loaded"],
        result["counts"]["skipped"],
        result["counts"]["failed"],
    )


def warn_missing_keys(settings: Settings) -> None:
    """启动提示（review 修复）：缺失必需密钥时逐条告警，而非静默缺省。

    抽取为独立函数以便单元测试直接验证告警行为。
    """
    for key_name in settings.missing_required_keys():
        logger.warning(
            "缺失必需密钥: %s，相关能力不可用；请在 .env 中配置后重启服务",
            key_name,
        )


class FrontendStaticMount(Mount):
    """仅当前端目录中存在对应文件时才 FULL 匹配的静态挂载（ticket 05）。

    普通 `app.mount("/", StaticFiles(...))` 会遮蔽挂载之后注册的所有
    路由——既有契约允许在 create_app 之后追加路由（见
    tests/test_api.py 的 /boom 调试路由），本挂载对前端目录中不存在的
    路径返回 PARTIAL，让路由表继续匹配后续路由；存在时才 FULL 命中。
    """

    def __init__(self, frontend_dir: Path, name: str = "frontend") -> None:
        self.frontend_dir = Path(frontend_dir).resolve()
        super().__init__(
            "/",
            app=StaticFiles(directory=str(self.frontend_dir), html=True),
            name=name,
        )

    def matches(self, scope: Mapping[str, Any]) -> tuple[Any, dict[str, Any]]:
        match, child_scope = super().matches(scope)
        if match != Match.FULL:
            return match, child_scope
        if self._target_exists(scope.get("path", "")):
            return match, child_scope
        # 前端目录中不存在该资源 → 降级为 PARTIAL，允许后续路由命中
        return Match.PARTIAL, child_scope

    def _target_exists(self, url_path: str) -> bool:
        """判断请求路径是否映射到前端目录中真实存在的文件/目录。

        根路径直接命中（目录存在才挂载，html=True 时服务 index.html）；
        同时做路径穿越防护（resolve 后必须仍位于前端目录内）。
        """
        rel = unquote(url_path).lstrip("/")
        if not rel:
            return True
        target = self.frontend_dir / rel
        try:
            target.resolve().relative_to(self.frontend_dir)
        except ValueError:
            return False
        return target.exists()


def mount_frontend(app: FastAPI, settings: Settings) -> None:
    """静态挂载 frontend/ 单页前端（ticket 05）。

    - 目录取 settings.frontend_dir（默认 PROJECT_ROOT/frontend，
      可经环境变量 FRONTEND_DIR 覆盖）；
    - 目录存在才挂载，不存在则跳过并打 warning（前后端可独立演进）；
    - 挂载点 "/"（html=True：GET / 与 /index.html 均返回页面）注册在
      API 路由之后 → /api/* 优先命中 API，其余路径回落静态资源
      （未命中的路径再继续匹配后续路由，见 FrontendStaticMount）。
    """
    frontend_dir = settings.frontend_dir
    if not frontend_dir.is_dir():
        logger.warning("frontend 目录不存在，跳过静态挂载: %s", frontend_dir)
        return
    app.router.routes.append(FrontendStaticMount(frontend_dir))
    logger.info("静态前端已挂载: %s", frontend_dir)


def create_app(settings: Settings | None = None) -> FastAPI:
    """应用工厂：创建并配置 FastAPI 实例。

    参数:
        settings: 预构建配置；缺省时按环境变量/.env 即时加载。
    """
    settings = settings or Settings()
    app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)
    app.state.settings = settings

    # 健康检查与后续业务路由（ticket 03/04 在 api_router 上扩展）
    app.include_router(api_router)

    # ticket 05: 放开本地 CORS —— 前端为独立 frontend/ 目录，
    # 允许 file:// 直开浏览器调试时跨域调用 http://127.0.0.1:<port>/api/chat；
    # 正式部署应收紧 allow_origins（MVP 本地开发阶段全放开）。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ticket 05: 静态挂载单页前端（目录存在才挂载，缺失告警跳过）
    mount_frontend(app, settings)

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """全局异常处理器：统一 JSON 错误结构 {detail: ...} + HTTP 500。

        真实异常与调用链写入服务端日志，客户端只收到可读的通用消息。
        """
        logger.error(
            "未处理异常: %s %s",
            request.method,
            request.url.path,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})

    return app


# uvicorn app.main:app 引用的模块级实例
app: FastAPI = create_app()
