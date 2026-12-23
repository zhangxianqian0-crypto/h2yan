import os
import re
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[1]
HUB_URL = "https://aihubmix.com/v1"


class Settings(BaseModel, frozen=True):
    provider: Literal["bailian", "aihubmix"]
    key: SecretStr
    name: str
    url: str
    timeout: float = Field(gt=0, le=60)
    tokens: int = Field(ge=256, le=4096)
    temperature: float = Field(ge=0, le=1)
    retries: int = Field(ge=0, le=1)

    @model_validator(mode="after")
    def restrict_endpoint(self):
        if self.provider == "aihubmix":
            if self.url != HUB_URL:
                raise ValueError("AIHubMix endpoint")
        elif not re.fullmatch(
            r"https://(?:dashscope|[a-z0-9-]+\.cn-beijing\.maas)\.aliyuncs\.com/compatible-mode/v1",
            self.url,
        ):
            raise ValueError("region")
        return self

    @field_validator("name")
    @classmethod
    def priced(cls, v):
        if v != "qwen-plus":
            raise ValueError("price review required")
        return v


def settings(provider="bailian"):
    defaults = dotenv_values(ROOT / ".env.example", interpolate=False)
    vals = defaults | dotenv_values(ROOT / ".env", interpolate=False) | os.environ
    hub = provider == "aihubmix"
    return Settings(
        provider=provider,
        key=vals["AIHUBMIX_API_KEY" if hub else "MODEL_API_KEY"] or "",
        url=HUB_URL if hub else vals["MODEL_BASE_URL"],
        name=vals["MODEL_NAME"],
        timeout=vals["MODEL_TIMEOUT"],
        tokens=vals["MODEL_MAX_TOKENS"],
        temperature=vals["MODEL_TEMPERATURE"],
        retries=vals["MODEL_RETRIES"],
    )
