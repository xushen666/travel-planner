"""智旅通 TravelMate 配置层（ticket 01）。

基于 pydantic-settings：
- 默认值全部来自 spec.md / ADR / ticket 01 的字面量；
- 环境变量可覆盖（pydantic-settings 默认行为，大小写不敏感）；
- 可选 env_file：travel-agent 根目录下的 .env（若存在）；
- 密钥类配置为 Optional：缺失时应用照常启动，仅在真正使用时才报错（ticket 01 关键设计）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录：backend/app/config.py -> parents[0]=app, [1]=backend, [2]=travel-agent 根
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]

# .env 位于 travel-agent 根目录（若存在则加载；不存在时静默忽略）
ENV_FILE: Path = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    """应用配置：字段即契约，默认值来自规格字面量。"""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 应用 ----
    app_name: str = "智旅通 TravelMate"
    app_version: str = "0.1.0"

    # ---- 模型（ADR-0003）----
    chat_model_name: str = "deepseek-v4-flash"
    embedding_model_name: str = "text-embedding-v4"

    # ---- 外部能力（ADR-0002）：mock 本地离线 | amap 真实高德 ----
    external_provider: Literal["mock", "amap"] = "mock"

    # ---- 知识库检索（ticket 02 生效）----
    collection_name: str = "travelmate_kb"
    retrieval_k: int = Field(default=3, ge=1)

    # ---- 知识库向量化（ticket 02）----
    # 切分参数：沿用智扫通已验证参数（spec.md：chunk 200 / overlap 20）
    chunk_size: int = Field(default=200, ge=1)
    chunk_overlap: int = Field(default=20, ge=0)
    # Chroma 持久化目录：backend/data/vectorstore（已被 .gitignore 忽略）
    vectorstore_dir: Path = PROJECT_ROOT / "backend" / "data" / "vectorstore"
    # 已入库文件的 MD5 清单：backend/data/knowledge_md5.txt（运行产物，不提交）
    knowledge_md5_file: Path = PROJECT_ROOT / "backend" / "data" / "knowledge_md5.txt"

    # ---- 路径（默认相对项目根解析为绝对路径）----
    data_dir: Path = PROJECT_ROOT / "backend" / "data"
    knowledge_dir: Path = PROJECT_ROOT / "data" / "knowledge"
    prompts_dir: Path = PROJECT_ROOT / "data" / "prompts"
    log_dir: Path = PROJECT_ROOT / "backend" / "logs"
    frontend_dir: Path = PROJECT_ROOT / "frontend"

    # ---- 日志 ----
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # ---- 服务 ----
    host: str = "0.0.0.0"
    port: int = 8000

    # ---- 密钥（Optional：缺失时应用必须能正常启动，只在真正使用时才报错）----
    deepseek_api_key: str | None = None
    dashscope_api_key: str | None = None
    amap_api_key: str | None = None

    @field_validator("knowledge_dir", "prompts_dir", "frontend_dir", "data_dir",
                     "log_dir", "vectorstore_dir", "knowledge_md5_file")
    @classmethod
    def project_path(cls, path: Path) -> Path:
        """配置文件中的相对路径统一从项目根目录解析。"""
        return path if path.is_absolute() else PROJECT_ROOT / path

    def secret_values(self) -> list[str]:
        """非空密钥值列表：供日志脱敏过滤器使用（绝不打印明文）。"""
        return [
            v
            for v in (self.deepseek_api_key, self.dashscope_api_key, self.amap_api_key)
            if v
        ]

    def missing_required_keys(self) -> list[str]:
        """缺失的必需密钥名（供启动提示）：聊天/嵌入密钥必需，高德密钥仅 amap 模式必需。"""
        missing: list[str] = []
        if not self.deepseek_api_key:
            missing.append("DEEPSEEK_API_KEY（聊天模型）")
        if not self.dashscope_api_key:
            missing.append("DASHSCOPE_API_KEY（嵌入模型）")
        if self.external_provider == "amap" and not self.amap_api_key:
            missing.append("AMAP_API_KEY（amap 模式）")
        return missing
