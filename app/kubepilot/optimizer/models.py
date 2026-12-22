from pydantic import BaseModel, ConfigDict, Field


class WorkloadMetrics(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    namespace: str = Field(min_length=1, max_length=63)
    workload: str = Field(min_length=1, max_length=253)
    cpu_millicores: float = Field(gt=0)
    memory_mib: float = Field(gt=0)
    metrics_age_seconds: float = Field(ge=0)
    slo_breach: bool = False
    oom_count_24h: int | None = Field(default=None, ge=0)
    cpu_throttling_ratio: float | None = Field(default=None, ge=0.0, le=1.0)


class ResourceRecommendation(BaseModel):
    cpu_request_millicores: int | None = Field(default=None, gt=0)
    memory_request_mib: int | None = Field(default=None, gt=0)
    rationale: list[str]
    requires_investigation: bool = False
