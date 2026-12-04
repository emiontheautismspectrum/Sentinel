"""openEO credential handling: no network, openeo.connect is replaced by a fake."""

import openeo
import pytest

from pipeline import run
from pipeline.errors import PipelineError
from pipeline.sources import copernicus

CID, SECRET = "OPENEO_AUTH_CLIENT_ID", "OPENEO_AUTH_CLIENT_SECRET"
ARGS = ["--aoi", "x", "--before", "2023-06-01/2023-08-31", "--after", "2024-06-01/2024-08-31"]


class FakeConnection:
    def __init__(self):
        self.calls = []

    def authenticate_oidc_client_credentials(self):
        self.calls.append("client_credentials")

    def authenticate_oidc(self):
        self.calls.append("interactive")


@pytest.fixture
def fake_openeo(monkeypatch):
    con = FakeConnection()
    opened = []

    def fake_connect(url):
        opened.append(url)
        return con

    monkeypatch.setattr(openeo, "connect", fake_connect)
    return con, opened


def _env(monkeypatch, cid=None, secret=None):
    for name, value in ((CID, cid), (SECRET, secret)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def test_non_interactive_without_credentials_fails_before_any_login(monkeypatch, fake_openeo):
    con, opened = fake_openeo
    _env(monkeypatch)
    with pytest.raises(PipelineError, match="OPENEO_AUTH_CLIENT_ID and OPENEO_AUTH_CLIENT_SECRET"):
        copernicus.connect(non_interactive=True)
    assert opened == [] and con.calls == []


@pytest.mark.parametrize("cid,secret,missing", [("abc", None, SECRET), (None, "xyz", CID), ("abc", "  ", SECRET)])
@pytest.mark.parametrize("non_interactive", [True, False])
def test_half_set_credentials_fail(monkeypatch, fake_openeo, cid, secret, missing, non_interactive):
    con, opened = fake_openeo
    _env(monkeypatch, cid, secret)
    with pytest.raises(PipelineError, match=missing):
        copernicus.connect(non_interactive=non_interactive)
    assert opened == [] and con.calls == []


@pytest.mark.parametrize("non_interactive", [True, False])
def test_full_credentials_use_client_credentials_flow(monkeypatch, fake_openeo, non_interactive):
    con, _ = fake_openeo
    _env(monkeypatch, "abc", "xyz")
    copernicus.connect(non_interactive=non_interactive)
    assert con.calls == ["client_credentials"]


def test_interactive_without_credentials_uses_browser_login(monkeypatch, fake_openeo):
    con, _ = fake_openeo
    _env(monkeypatch)
    copernicus.connect(non_interactive=False)
    assert con.calls == ["interactive"]


@pytest.mark.parametrize("tty,extra,expected", [
    (False, [], True),                       # piped / scheduled: non-interactive by default
    (True, [], False),                       # terminal: interactive by default
    (True, ["--non-interactive"], True),
    (False, ["--interactive"], False),
])
def test_cli_interactivity_default_follows_stdin(monkeypatch, tty, extra, expected):
    monkeypatch.setattr(run, "_stdin_is_tty", lambda: tty)
    assert run.parse_args(ARGS + extra).non_interactive is expected


def test_cli_interactivity_flags_are_exclusive():
    with pytest.raises(SystemExit):
        run.parse_args(ARGS + ["--interactive", "--non-interactive"])


def _same_package_env():
    """Environment whose `import pipeline` finds the package under test (not another checkout)."""
    import os
    from pathlib import Path

    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(run.__file__).resolve().parents[1]) + os.pathsep + env.get("PYTHONPATH", "")
    return env


@pytest.mark.parametrize("stdin", ["devnull", "pipe"])
def test_stdin_not_a_terminal_in_subprocess(stdin):
    """Windows reports isatty() True for NUL; the check must still say "not a terminal"."""
    import subprocess
    import sys

    code = "from pipeline.run import _stdin_is_tty, parse_args; " \
           "print(_stdin_is_tty(), parse_args(['--aoi','x','--before','2023-06-01/2023-08-31'," \
           "'--after','2024-06-01/2024-08-31']).non_interactive)"
    handle = subprocess.DEVNULL if stdin == "devnull" else subprocess.PIPE
    out = subprocess.run([sys.executable, "-c", code], stdin=handle, capture_output=True, text=True, timeout=120,
                         env=_same_package_env())
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["False", "True"]


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows console check")
def test_real_windows_console_is_interactive(tmp_path):
    """Positive case for GetConsoleMode: a process attached to its own console (hidden
    window) must be seen as interactive. Its stdout is not captured, so the answer
    goes through a file."""
    import subprocess
    import sys
    from pathlib import Path

    out = tmp_path / "tty.txt"
    code = ("import sys, pipeline.run as r; from pipeline.run import _stdin_is_tty; "
            "open(sys.argv[1], 'w').write(str(_stdin_is_tty()) + '|' + r.__file__)")
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 0  # SW_HIDE
    subprocess.run([sys.executable, "-c", code, str(out)], creationflags=subprocess.CREATE_NEW_CONSOLE,
                   startupinfo=info, timeout=120, check=True, env=_same_package_env())
    answer, module = out.read_text().split("|")
    assert answer == "True"
    assert Path(module).resolve() == Path(run.__file__).resolve()  # the code under test was checked
