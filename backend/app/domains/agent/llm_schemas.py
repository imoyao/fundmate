# -*- coding: utf-8 -*-
"""AI 模型设置相关请求 schema（OpenRouter 免费档 / BYOK 自定义配置 / 每轮选择）。"""

from typing import Optional

from pydantic import BaseModel, Field


class AgentModelSelectionRequest(BaseModel):
    """PUT /api/agent/model-selection/ 请求体。"""

    kind: str = Field(default='system', description='system / openrouter_free / custom')
    model: Optional[str] = Field(default=None, description='OpenRouter 免费模型 id')
    config_id: Optional[int] = Field(default=None, description='自定义配置 id（kind=custom 时必填）')


class LlmConfigCreateRequest(BaseModel):
    """POST /api/agent/llm-configs/ 请求体。"""

    name: str = Field(..., description='配置名称（用户内唯一）')
    base_url: str = Field(..., description='OpenAI 兼容厂商根地址（https）')
    model_id: str = Field(..., description='模型 ID')
    api_key: str = Field(..., description='厂商 API Key（只写入加密存储）')
    supports_response_format: bool = Field(default=False, description='上游是否支持 response_format')


class LlmConfigUpdateRequest(BaseModel):
    """PUT /api/agent/llm-configs/<id>/ 请求体（字段均可选）。"""

    name: Optional[str] = None
    base_url: Optional[str] = None
    model_id: Optional[str] = None
    api_key: Optional[str] = None
    supports_response_format: Optional[bool] = None


class LlmProbeRequest(BaseModel):
    """POST /api/agent/llm-configs/probe/ 请求体：探查厂商可用模型列表。"""

    base_url: Optional[str] = None
    api_key: Optional[str] = None
    config_id: Optional[int] = None


class LlmTestRequest(BaseModel):
    """POST /api/agent/llm-configs/test/ 请求体：最小对话连通性测试。"""

    base_url: Optional[str] = None
    model_id: Optional[str] = None
    api_key: Optional[str] = None
    config_id: Optional[int] = None
