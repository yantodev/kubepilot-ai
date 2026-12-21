import pytest
from pydantic import ValidationError

from kubepilot.core.config import Settings


@pytest.mark.parametrize("changes", [
    {"metrics_max_age_seconds": 0},
    {"min_cpu_request_millicores": 100, "max_cpu_request_millicores": 50},
    {"min_memory_request_mib": 128, "max_memory_request_mib": 64},
])
def test_invalid_policy_configuration_fails_closed(changes):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **changes)
