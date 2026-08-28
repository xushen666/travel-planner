"""日志层契约测试（review 修复）：密钥脱敏 + 按天轮转。

期望值来自独立来源：脱敏后的占位符 ***、轮转配置字面量。

注意：本环境沙箱拒绝访问系统 TEMP 下的 pytest 临时根（WinError 5），
因此不用 pytest 的 tmp_path 夹具，改为工作区内的临时目录（自清理）。
"""

import uuid
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

import pytest

from app.logging_conf import logger, setup_logging


@pytest.fixture
def log_dir() -> Path:
    """沙箱兼容的日志临时目录：位于 tests/ 下，测试后清理。"""
    base = Path(__file__).resolve().parent
    d = base / f".tmp_logs_{uuid.uuid4().hex[:8]}"
    d.mkdir(parents=True, exist_ok=True)
    yield d
    # 先关闭 logger 上所有 handler（释放文件句柄，Windows 下才能删除）
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    for f in d.iterdir():
        try:
            f.unlink()
        except OSError:
            pass
    try:
        d.rmdir()
    except OSError:
        pass


class TestRedaction:
    """密钥脱敏：日志文本中不得出现密钥明文（review 修复，P0）。"""

    def test_secret_value_redacted_in_file(self, log_dir: Path) -> None:
        secret = "sk-super-secret-value"
        setup_logging(log_dir, level="DEBUG", console=False, secrets=[secret])
        logger.info("调用外部 API 失败: key=%s", secret)
        text = (log_dir / "agent.log").read_text(encoding="utf-8")
        assert secret not in text
        assert "***" in text

    def test_no_secrets_configured_passes_message_through(self, log_dir: Path) -> None:
        setup_logging(log_dir, level="DEBUG", console=False)
        logger.info("普通消息")
        text = (log_dir / "agent.log").read_text(encoding="utf-8")
        assert "普通消息" in text


class TestRotation:
    """按天轮转契约（review 修复，P1）：跨午夜自动切分，保留 7 天。"""

    def test_file_handler_rotates_at_midnight(self, log_dir: Path) -> None:
        setup_logging(log_dir, console=False)
        file_handler = logger.handlers[-1]
        assert isinstance(file_handler, TimedRotatingFileHandler)
        # TimedRotatingFileHandler 内部把 when 规范化为大写
        assert file_handler.when == "MIDNIGHT"
        assert file_handler.backupCount == 7
