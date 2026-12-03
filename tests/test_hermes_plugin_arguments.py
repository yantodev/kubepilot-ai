"""Invalid model args cannot trigger settings, secrets or network access."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("args", [
    {"namespace": ""}, {"namespace": "UPPER"}, {"namespace": "a/b"},
    {"namespace": "x" * 64}, {"namespace": None}, {"namespace": 7},
    {"limit": 0}, {"limit": 201}, {"limit": True}, {"limit": "2"},
    {"limit": 1.5}, [], None,
])
def test_bad_arguments_are_refused_before_profile_access(args):
    path = Path(__file__).resolve().parents[1] / "plugins/hermes/kubepilot"
    spec = importlib.util.spec_from_file_location(
        "arg_plugin", path / "__init__.py", submodule_search_locations=[str(path)]
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    class NoAccess:
        def get_config(self, *args, **kwargs):
            pytest.fail("Invalid tool args attempted to resolve operator config")

    tools = sys.modules["arg_plugin.tools"]
    for operation in ("workloads", "recommendations"):
        reply = json.loads(tools.make_handler(NoAccess(), operation)(args))
        assert reply["success"] is False
        assert reply["error"]["code"] == "invalid_arguments"
