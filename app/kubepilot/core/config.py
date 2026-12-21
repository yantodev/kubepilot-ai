from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "KubePilot AI"
    app_env: str = "development"
    log_level: str = "INFO"
    prometheus_url: str = "http://localhost:9090"
    prometheus_timeout_seconds: float = 10.0
    llm_base_url: str = "https://bvk-dev-codex-lb.peentar.dev/backend-api/codex"
    llm_model: str = "gpt-5.6-luna"
    llm_wire_api: str = "responses"
    llm_timeout_seconds: float = 30.0
    prometheus_bearer_token: SecretStr = SecretStr("")
    prometheus_config_file: Path = Path(".run/prometheus.json")
    prometheus_allowed_hosts: str = ""
    metrics_max_age_seconds: int = Field(default=120, ge=1)
    cpu_safety_factor: float = Field(default=1.30, ge=1.0, le=3.0)
    memory_safety_factor: float = Field(default=1.20, ge=1.0, le=3.0)
    min_cpu_request_millicores: int = Field(default=50, ge=1)
    max_cpu_request_millicores: int = Field(default=8000, ge=1)
    min_memory_request_mib: int = Field(default=64, ge=1)
    max_memory_request_mib: int = Field(default=32768, ge=1)
    auth_enabled: bool = False
    auth_jwks_url: str = ""
    auth_issuer: str = ""
    auth_audience: str = ""
    auth_role_client_id: str = ""
    database_url: str = "sqlite:///./kubepilot.db"
    dynamic_tuning_enabled: bool = False
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @model_validator(mode="after")
    def validate_resource_bounds(self) -> "Settings":
        if self.min_cpu_request_millicores > self.max_cpu_request_millicores:
            raise ValueError("Minimum CPU request cannot exceed maximum CPU request")
        if self.min_memory_request_mib > self.max_memory_request_mib:
            raise ValueError("Minimum memory request cannot exceed maximum memory request")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
