"""cuprum.sh --docker, for real (needs docker; run with CUPRUM_DOCKER_TESTS=1)."""
import http.client
import json
import os
import signal
import socket
import subprocess
import time
from pathlib import Path

import pytest

from mini_board import write_mini
from server_common import AUTH, TOKEN

pytestmark = pytest.mark.skipif(os.environ.get("CUPRUM_DOCKER_TESTS") != "1", reason="set CUPRUM_DOCKER_TESTS=1 (needs docker)")
SCRIPT = Path(__file__).resolve().parent.parent / "cuprum.sh"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.delenv("CUPRUM_PROJECTS", raising=False)
    write_mini(tmp_path / "work" / "Mini")
    return tmp_path / "work" / "Mini"


def test_run_returns_the_exit_code_and_writes_results_as_the_user(project):
    p = subprocess.run([str(SCRIPT), "--docker", project.name, "--run", "--only", "integrity.drc"],
                       capture_output=True, text=True, timeout=900, cwd=project.parent)            # a path relative to the caller
    assert p.returncode in (0, 1), p.stderr
    assert any(line.startswith("[") for line in p.stdout.splitlines())
    results = project / "cuprum-results"
    assert (results / "latest").exists() and results.stat().st_uid == os.getuid() and (results / "latest").stat().st_uid == os.getuid()
    assert (p.returncode == 1) == any(line.startswith("[FAIL]") for line in p.stdout.splitlines())


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_listens_on_loopback_only_and_refuses_foreign_hosts(project):
    port = free_port()
    proc = subprocess.Popen([str(SCRIPT), "--docker", str(project), "--no-browser", "--port", str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        for _ in range(200):
            try:
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                c.request("GET", "/api/state", headers=AUTH)
                r = c.getresponse()
                assert r.status == 200 and json.loads(r.read())["project"]["name"] == "Mini"
                break
            except (ConnectionError, OSError):
                time.sleep(0.5)
        else:
            pytest.fail("the server did not answer")
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.putrequest("GET", "/api/state", skip_host=True)
        c.putheader("Host", "evil.example")
        c.endheaders()
        r = c.getresponse()
        r.read()
        assert r.status == 403
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/api/browse?dir=/etc", headers=AUTH)
        r = c.getresponse()
        r.read()
        assert r.status == 403
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/api/state")
        r = c.getresponse()
        r.read()
        assert r.status == 401
        host = socket.gethostbyname(socket.gethostname())
        if not host.startswith("127."):
            with pytest.raises(OSError):
                socket.create_connection((host, port), timeout=3)
    finally:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
