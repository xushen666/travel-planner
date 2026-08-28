"""智旅通 TravelMate 统一日志（ticket 01 + review 修复）。

- 控制台 + 按天轮转文件（TimedRotatingFileHandler：跨午夜自动切分，保留 7 天）
- 密钥脱敏：RedactingFormatter 在格式化后把已知密钥值替换为 ***
- 级别可配置；提供模块级 logger 供全应用复用
"""

from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

# 应用统一 logger：所有模块通过 `from app.logging_conf import logger` 复用
logger: logging.Logger = logging.getLogger("travelmate")

_DEFAULT_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


class RedactingFormatter(logging.Formatter):
    """格式化后脱敏：把 record 文本中的密钥值替换为 ***。

    在 format() 层面做（而非 Filter），确保异常 traceback 等多行
    文本同样被脱敏——异常消息里可能内嵌带 key 的 URL 或 401 body。
    """

    def __init__(self, fmt: str, secrets: list[str] | None = None) -> None:
        super().__init__(fmt)
        self._secrets = [s for s in (secrets or []) if s]

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def setup_logging(
    log_dir: Path,
    level: str = "INFO",
    console: bool = True,
    secrets: list[str] | None = None,
) -> logging.Logger:
    """配置统一日志：控制台 + 按天轮转文件，密钥脱敏。

    参数:
        log_dir: 日志目录（可配置，默认 backend/logs）。
        level: 日志级别（INFO/DEBUG/WARNING/ERROR/CRITICAL）。
        console: 是否同时输出到控制台。
        secrets: 需脱敏的密钥值列表（来自 Settings.secret_values()）。
    返回:
        配置完成的 travelmate logger（幂等：重复调用会先清空旧 handler）。
    """
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)

    logger.setLevel(level.upper())
    logger.propagate = False

    # 幂等：清空既有 handler，避免重复配置产生重复日志
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = RedactingFormatter(_DEFAULT_FORMAT, secrets)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    # 按天轮转：跨午夜自动切分（agent.log → agent.log.2026-08-27），保留最近 7 天
    file_handler = TimedRotatingFileHandler(
        log_dir / "agent.log", when="midnight", backupCount=7, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger
