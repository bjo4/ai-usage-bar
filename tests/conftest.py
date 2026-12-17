"""pytest setup. Every test runs inside a throw-away HOME, so nothing here can read or change the real
accounts, Keychain or config file. The environment is prepared before ai_usage_bar is imported, because
the package works out its paths (and the interface language) at import time."""
import atexit, os, shutil, sys, tempfile

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
FAKEBIN = os.path.join(TESTS, "fakebin")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="ai-usage-test-"))
atexit.register(shutil.rmtree, HOME, True)

os.environ.update(HOME=HOME, AI_USAGE_LANG="zh", AI_USAGE_NO_UPDATE_CHECK="1", AI_USAGE_NO_TOKEN_LOG="1")
for _k in ("AI_USAGE_CONFIG", "AI_USAGE_ACCOUNT", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CODEX_HOME",
           "AGY_FAMILY", "LC_ALL", "LC_MESSAGES"):
    os.environ.pop(_k, None)
sys.path.insert(0, os.path.join(ROOT, "src"))

from ai_usage_bar import common  # noqa: E402


@pytest.fixture(autouse=True)
def clean_home():
    """Each test starts with an empty HOME."""
    for name in os.listdir(HOME):
        path = os.path.join(HOME, name)
        shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)
    yield


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    """Unit tests never run the macOS `security` tool. Tests that need stored tokens use `file_secrets`."""
    def refuse(*args, **kwargs):
        raise AssertionError("a unit test tried to run `security`; use the file_secrets fixture")
    monkeypatch.setattr(common, "_security", refuse)


@pytest.fixture
def file_secrets(monkeypatch):
    """Store tokens as files under the test HOME on every platform (the Linux backend)."""
    monkeypatch.setattr(common, "IS_MAC", False)


@pytest.fixture
def fake_curl(monkeypatch, tmp_path):
    """Put tests/fakebin first on PATH; returns the directory the fake curl reads answers from and logs into."""
    d = tmp_path / "curl"
    d.mkdir()
    monkeypatch.setenv("FAKE_CURL_DIR", str(d))
    monkeypatch.setenv("PATH", FAKEBIN + os.pathsep + os.environ["PATH"])
    return d


def write_config(data):
    import json
    os.makedirs(os.path.dirname(common.CONFIG), exist_ok=True)
    with open(common.CONFIG, "w") as f:
        json.dump(data, f)
