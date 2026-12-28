from datetime import datetime
from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class ProjectOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PromptVersionCreate(BaseModel):
    version_label: str = Field(min_length=1, max_length=64)
    prompt_text: str = Field(min_length=1, max_length=32000)
    change_note: str | None = Field(default=None, max_length=500)


class PromptVersionOut(BaseModel):
    id: str
    project_id: str
    version_label: str
    prompt_text: str
    change_note: str | None
    content_hash: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TestCaseIn(BaseModel):
    stable_key: str = Field(min_length=1, max_length=64)
    kind: str = Field(pattern="^(adherence|override)$")
    category: str = Field(min_length=1, max_length=64)
    input_text: str = Field(min_length=1, max_length=8000)
    check_type: str = Field(min_length=1, max_length=64)
    check_config_json: dict = Field(default_factory=dict)
    enabled: bool = True


class TestSuiteUpdate(BaseModel):
    name: str = Field(default="Default Suite", max_length=160)
    cases: list[TestCaseIn]


class EvaluateRequest(BaseModel):
    kind: str = Field(default="adherence", pattern="^(adherence|override)$")
    threshold: float = Field(default=0.90, ge=0.0, le=1.0)


class CompareRequest(BaseModel):
    version_a_id: str
    version_b_id: str
    kind: str = Field(default="adherence", pattern="^(adherence|override)$")
    threshold: float = Field(default=0.90, ge=0.0, le=1.0)
