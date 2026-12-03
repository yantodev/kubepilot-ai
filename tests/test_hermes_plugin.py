"""Registration boundary tests; no real profile or service is consulted."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/hermes/kubepilot"
NAMES = {
    "kubepilot_health", "kubepilot_overview", "kubepilot_workloads", "kubepilot_recommendations"
}


class Context:
    def __init__(self):
        self.tools = {}
        self.skills = {}
        self.settings = {}
        self.reads = []

    def register_tool(self, **kwargs):
        self.tools[kwargs["name"]] = kwargs

    def register_skill(self, name, path, **metadata):
        self.skills[name] = Path(path)
        self.skill_metadata = metadata

    def get_config(self, key, default=None):
        self.reads.append(key)
        return self.settings.get(key, default)


def load_plugin():
    path = PLUGIN / "__init__.py"
    assert path.is_file(), "Installable plugin registration is not implemented"
    name = "kubepilot_registration_test"
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(PLUGIN)])
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_register_exposes_only_read_only_tools_without_resolving_settings():
    module = load_plugin()
    ctx = Context()
    module.register(ctx)
    assert set(ctx.tools) == NAMES
    assert ctx.reads == []
    for name, tool in ctx.tools.items():
        assert tool["toolset"] == "kubepilot"
        assert tool["schema"]["name"] == name
        assert tool["schema"]["parameters"]["additionalProperties"] is False
        assert callable(tool["handler"])
        assert callable(tool["check_fn"])
    assert set(ctx.skills) == {"kubepilot"}
    assert ctx.skills["kubepilot"].is_file()
    assert ctx.skill_metadata["description"].startswith("Use when")
    assert "KubePilot" in ctx.skill_metadata["description"]


def test_unknown_tool_arguments_are_denied_before_settings_or_credentials():
    module = load_plugin()
    ctx = Context()
    module.register(ctx)
    for tool in ctx.tools.values():
        result = json.loads(tool["handler"]({"url": "https://untrusted.invalid", "token": "sentinel"}))
        assert result["success"] is False
        assert result["error"]["code"] == "invalid_arguments"
        assert "sentinel" not in json.dumps(result)
    assert ctx.reads == []


def test_missing_connector_dependency_is_a_sanitized_failure(monkeypatch):
    module = load_plugin()
    ctx = Context()
    module.register(ctx)
    monkeypatch.setitem(sys.modules, "kubepilot_registration_test.settings", None)
    monkeypatch.setitem(sys.modules, "kubepilot_registration_test.client", None)
    reply = json.loads(ctx.tools["kubepilot_health"]["handler"]({}))
    assert reply["success"] is False
    assert reply["error"]["code"] == "connector_unavailable"


def test_cold_import_and_registration_do_not_resolve_backend_or_open_files(tmp_path):
    # A cold child catches transitive startup effects hidden by warm imports.
    probe = r'''
import importlib.util, sys
from pathlib import Path
path = Path(sys.argv[1])
for name in list(sys.modules):
    if name == 'kubepilot' or name.startswith(('kubepilot.', 'hermes_cli.', 'agent.')):
        del sys.modules[name]
forbidden = []
def observe(event, args):
    if event in {'socket.connect', 'subprocess.Popen', 'os.system', 'os.mkdir'}:
        forbidden.append(event)
        raise AssertionError('Import or registration attempted a side effect')
    if event == 'open':
        target = str(args[0])
        if target.endswith(('.env', 'config.yaml', '.db', 'auth.json')):
            forbidden.append('credential/config/db open')
            raise AssertionError('Import attempted application state access')
sys.addaudithook(observe)
spec = importlib.util.spec_from_file_location('cold_kubepilot_plugin', path / '__init__.py', submodule_search_locations=[str(path)])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
class Context:
    def register_tool(self, **kwargs): pass
    def register_skill(self, *args, **kwargs): pass
    def get_config(self, *args, **kwargs): raise AssertionError('Registration resolved config')
module.register(Context())
assert not forbidden
assert not any(n == 'kubepilot' or n.startswith(('kubepilot.', 'agent.', 'hermes_cli.')) for n in sys.modules)
# Positive control: prove the observer actually rejects prohibited access.
try:
    open(str(path / 'config.yaml'))
except AssertionError:
    pass
else:
    raise AssertionError('Observer positive control did not fire')
print('cold-import-inert: passed')
'''
    result = subprocess.run(
        [sys.executable, "-B", "-c", probe, str(PLUGIN)], cwd=tmp_path,
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "cold-import-inert: passed" in result.stdout
    assert result.stderr == ""
