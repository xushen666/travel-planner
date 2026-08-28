"""智旅通 TravelMate API 数据模型（ticket 04：POST /api/chat 契约）。

请求: {message: str, history: [{role, content}] | null}
响应: {answer: str, trace: [{name, args, result}], scenario: "qa" | "plan"}

校验规则：
- message 非空（空白字符串同样拒绝）→ 422 由 Pydantic 处理；
- history.role 限定 user / assistant → 非法角色 422。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# 领域词汇：行程方案 / 工具轨迹 / 场景标识（见 CONTEXT.md）


class ChatMessage(BaseModel):
    """单条历史消息（对话上下文，由前端回传）。"""

    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """POST /api/chat 请求体。"""

    message: str = Field(min_length=1)
    history: list[ChatMessage] | None = None

    @field_validator("message")
    @classmethod
    def message_not_blank(cls, value: str) -> str:
        """message 必须非空：仅空白字符同样拒绝（契约：参数不全由 Agent 反问补齐）。"""
        if not value.strip():
            raise ValueError("message 不能为空")
        return value


class TraceEntry(BaseModel):
    """工具轨迹单条记录（工具名/入参/结果摘要，用于可观测与调试）。"""

    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    result: str


class ChatResponse(BaseModel):
    """POST /api/chat 响应体（结构化 JSON，前端可靠渲染）。"""

    answer: str
    trace: list[TraceEntry] = Field(default_factory=list)
    scenario: Literal["qa", "plan"]
