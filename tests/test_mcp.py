"""The MCP server (cuprum/api/mcp.py): every tool through an MCP client, the size of its answers, what it may write,
progress and cancelling, and a session over stdio where nothing but the protocol may reach stdout."""
import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor

import pytest
from mcp import Client, StdioServerParameters
from PIL import Image

from boards_common import REPO, copy_into
from cuprum.api import mcp
from cuprum.checks import Check, Finding, Result
from cuprum.session import Refused, Session

TOOLS = {"open_project", "get_settings", "propose_current", "set_settings", "run_checks", "get_findings", "get_map",
         "get_report", "accept_finding", "compare_runs", "resistance"}
MAX_ANSWER = 20000
TOML = """schema = 1
[environment]
ambient_c = 30          # the lab

[nets."/STRIP"]
v_max = 12

[[currents]]
name = "strip"
net = "/STRIP"
injections = [ { pad = "J1.1", amps = 10 }, { pad = "J2.1", amps = -10 } ]
"""


def run_async(coroutine):
    """In a thread of its own: a browser test in the same worker may have left an event loop running in this one."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(asyncio.run, coroutine).result(timeout=300)


class Agent:
    def __init__(self, client):
        self.client = client

    async def call(self, tool, error=False, progress=None, **arguments):
        """The answer of a tool (parsed JSON, or the text of an error), whose size is always bounded."""
        result = await self.client.call_tool(tool, arguments, progress_callback=progress)
        text = "".join(c.text for c in result.content if c.type == "text")
        assert result.is_error == error, text
        assert len(text) <= MAX_ANSWER, f"{tool}: {len(text)} characters"
        self.content = result.content
        return text if error else json.loads(text)


def with_agent(session, body):
    async def go():
        async with Client(mcp.build(session)) as client:
            return await body(Agent(client))
    return run_async(go())


def toml(folder):
    return tomllib.loads((folder / "cuprum.toml").read_text())


def add_field(folder, sch, ref, name, value):
    """Give the symbol `ref` a field, as the person would in KiCad."""
    path = folder / sch
    text = path.read_text()
    mark = f'(property "Reference" "{ref}"'
    assert text.count(mark) == 1
    path.write_text(text.replace(mark, f'(property "{name}" "{value}"\n(at 0 0 0)\n(effects (hide yes))\n)\n{mark}'))


@pytest.fixture
def fake(monkeypatch):
    """One check whose findings and duration the test sets."""
    state = type("", (), {"findings": [("error", "bad")], "hold": None, "started": threading.Event()})()

    def run(ctx):
        state.started.set()
        while state.hold and not state.hold.wait(0.05):
            ctx.progress("waiting")
        status = "fail" if any(s == "error" for s, _m in state.findings) else "pass"
        return Result(status, "done " * 100, [Finding(s, m, {"net": "/STRIP"}) for s, m in state.findings])
    checks = [Check("assembly.fake", "Assembly", "Fake", [], run)]
    for module in ("cuprum.runner", "cuprum.checks", "cuprum.session"):
        monkeypatch.setattr(f"{module}.all_checks", lambda: checks)
    return state


def test_tools_on_a_board(tmp_path):
    folder = copy_into(tmp_path, "strip", TOML)

    async def body(agent):
        assert {t.name for t in (await agent.client.list_tools()).tools} == TOOLS
        assert "No project" in await agent.call("get_settings", error=True)
        opened = await agent.call("open_project", path=str(folder))
        assert opened["project"] == "strip" and opened["board"]["layers"] == ["F.Cu", "B.Cu"] and opened["revision"]
        env = await agent.call("get_settings", section="environment")
        assert env["environment"]["ambient_c"] == [30, "declared", "declared in cuprum.toml"]
        assert env["environment"]["airflow"][1] == "default"
        nets = await agent.call("get_settings", section="nets", source="declared")
        assert [n["name"] for n in nets["items"]] == ["/STRIP"] and nets["items"][0]["v_max"][:2] == [12, "declared"]
        assert (await agent.call("get_settings", section="currents"))["items"][0]["source"] == "declared"
        for section in ("overview", "parts", "heatsinks", "power_tree"):
            await agent.call("get_settings", section=section)
        pads = await agent.call("propose_current", net="/STRIP")
        assert {p["pad"] for p in pads["pads"]} == {"J1.1", "J2.1"} and pads["cases"][0]["name"] == "strip"
        assert "/STRIP" in await agent.call("propose_current", error=True, net="STRIP")
        r = await agent.call("resistance", a="J1.1", b="J2.1")
        assert r["net"] == "/STRIP" and r["ohms"] > 0
        assert "Unknown pad" in await agent.call("resistance", error=True, a="J1.1", b="J9.9")
        assert "no results" in await agent.call("get_findings", error=True)

        told = []

        async def progress(done, total, message):
            told.append((done, total, message))
        ran = await agent.call("run_checks", progress=progress, only=["Current", "Thermal", "Integrity"])
        assert told and [t[0] for t in told] == sorted({t[0] for t in told}) and told[-1][0] <= told[-1][1]
        assert any(line.startswith(("PASS current.density", "WARN current.density")) for line in ran["checks"])
        assert "voltage.drop" in ran["not_run"]
        found = await agent.call("get_findings", limit=2)
        assert found["run"] == ran["run"] and len(found["items"]) <= 2 and found["total"] >= len(found["items"])

        maps = await agent.call("get_map")
        assert maps["total"] > 0
        first = next(m for m in maps["items"] if m["check"] == "current.density")
        about = await agent.call("get_map", map_id=first["id"])
        assert about["max"] >= about["min"] and about["colors"]
        picture = next(c for c in agent.content if c.type == "image")
        image = Image.open(io.BytesIO(base64.b64decode(picture.data)))
        assert image.format == "PNG" and max(image.size) <= 1500 and len(image.convert("RGB").getcolors(1 << 20)) > 10
        assert "no map" in await agent.call("get_map", error=True, map_id="nothing")

        report = await agent.call("get_report")
        assert os.path.isfile(report["report"])
        assert "two runs" in await agent.call("compare_runs", error=True)
        await agent.call("run_checks", only=["Current"], mode="quick")
        changed = await agent.call("compare_runs", include_still=True)
        assert changed["a"] == ran["run"] and set(changed["counts"]) == {"new", "fixed", "still"}
        assert "unknown check" in await agent.call("run_checks", error=True, only=["nothing"])

    with_agent(Session(), body)


def test_answers_are_bounded(tmp_path, fake):
    """Hundreds of long findings, and a board with dozens of nets and parts: every answer stays small."""
    fake.findings = [("warning", f"{n} " + "long " * 500) for n in range(400)] + [("error", "last")]
    folder = copy_into(tmp_path, "strip", TOML)

    async def body(agent):
        await agent.call("run_checks")
        found = await agent.call("get_findings", limit=1000)
        assert found["total"] == 401 and found["items"][0]["severity"] == "error" and found["next_offset"]
        more = await agent.call("get_findings", offset=found["next_offset"])
        assert more["items"][0]["id"] != found["items"][0]["id"]
        assert (await agent.call("get_findings", severity="error"))["total"] == 1
        await agent.call("run_checks")
        assert (await agent.call("compare_runs", include_still=True))["counts"]["still"] == 401
        await agent.call("open_project", path=str(copy_into(tmp_path, "Load")))
        for section in ("overview", "environment", "nets", "currents", "parts", "heatsinks", "power_tree"):
            await agent.call("get_settings", section=section, limit=1000)

    with_agent(Session.open(folder), body)


def test_writes_are_proposed_and_never_over_a_person(tmp_path):
    folder = copy_into(tmp_path, "strip", TOML)

    async def body(agent):
        before = (folder / "cuprum.toml").read_bytes()
        for patch in ({"environment": {"ambient_c": 50}}, {"nets": {"/STRIP": None}},
                      {"currents": [{"name": "strip", "remove": True}]}):
            assert "Nothing was written" in await agent.call("set_settings", error=True, patch=patch)
        assert "does not exist" in await agent.call("set_settings", error=True, patch={"nets": {"/NONE": {"v_max": 1}}})
        assert (folder / "cuprum.toml").read_bytes() == before
        revision = (await agent.call("get_settings", section="environment"))["revision"]
        done = await agent.call("set_settings", patch={"environment": {"airflow": "forced"}}, base_revision=revision)
        assert toml(folder)["environment"] == {"ambient_c": 30, "airflow": "forced", "proposed": ["airflow"]}
        assert "# the lab" in (folder / "cuprum.toml").read_text() and done["revision"] != revision
        assert "changed outside" in await agent.call("set_settings", error=True, patch={"environment": {"airflow": "natural"}},
                                                     base_revision=revision)
        env = await agent.call("get_settings", section="environment")
        assert env["environment"]["airflow"][:2] == ["forced", "proposed"]

    with_agent(Session.open(folder), body)


def test_symbol_fields_are_the_persons(tmp_path):
    """A value given in a Cuprum_* field is not overridden from cuprum.toml by a proposed change."""
    folder = copy_into(tmp_path, "Load")
    add_field(folder, "Load.kicad_sch", "U16", "Cuprum_P", "2")
    add_field(folder, "Load.kicad_sch", "R5", "Cuprum_R", "0.01")
    session = Session.open(folder)
    assert session.settings().values["parts"] and session.state.inferred.parts["U16"].power_w.source == "field"
    with pytest.raises(Refused) as refused:
        session.patch_settings({"parts": {"U16": {"power_w": 1, "t_max_c": 90}}}, proposed=True)
    assert refused.value.paths == ["parts.U16.power_w"] and not (folder / "cuprum.toml").exists()
    session.patch_settings({"parts": {"U16": {"t_max_c": 90}}}, proposed=True)     # no field says it
    session.patch_settings({"parts": {"U16": {"power_w": 1}}})                     # the person may
    assert toml(folder)["parts"]["U16"]["power_w"] == 1
    with pytest.raises(Refused) as refused:
        session.patch_settings({"links": {"R5": {"ohms": 0.001}}}, proposed=True)
    assert refused.value.paths == ["links.R5.ohms"]


def test_accept_is_marked(tmp_path, fake):
    folder = copy_into(tmp_path, "strip", TOML)

    async def body(agent):
        await agent.call("run_checks")
        finding = (await agent.call("get_findings"))["items"][0]["id"]
        assert "reason" in await agent.call("accept_finding", error=True, finding_id=finding, reason=" ")
        await agent.call("accept_finding", finding_id=finding, reason="meant to be")
        assert toml(folder)["accept"] == [{"id": finding, "reason": "proposed by an agent, not confirmed: meant to be"}]
        await agent.call("accept_finding", finding_id=finding, reason="again")
        ran = await agent.call("run_checks")
        assert ran["counts"]["fail"] == 0
        text = (folder / "cuprum.toml").read_text()
        (folder / "cuprum.toml").write_text(text.replace("proposed by an agent, not confirmed: again", "I checked it"))
        assert "Nothing was written" in await agent.call("accept_finding", error=True, finding_id=finding, reason="mine")
        assert toml(folder)["accept"][0]["reason"] == "I checked it"

    with_agent(Session.open(folder), body)


def test_cancelling_the_call_cancels_the_run(tmp_path, fake):
    fake.hold = threading.Event()
    session = Session.open(copy_into(tmp_path, "strip", TOML))

    async def body(agent):
        call = asyncio.create_task(agent.client.call_tool("run_checks", {}))
        assert await asyncio.to_thread(fake.started.wait, 60)
        assert "run is in progress" in await agent.call("open_project", error=True, path=str(session.project.dir))
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        until = time.monotonic() + 30
        while not session.job.finished and time.monotonic() < until:
            await asyncio.sleep(0.05)
        assert session.job.finished and session.job.result is None
        assert "no results" in await agent.call("get_findings", error=True)

    try:
        with_agent(session, body)
    finally:
        fake.hold.set()


# A server whose info() writes to stdout every way there is: Python, the descriptor and a program it starts.
NOISY = """
import os, subprocess, sys
from cuprum import session
info = session.Session.info
def noisy(self):
    print("noise from python")
    sys.stdout.write("noise without a newline")
    os.write(1, b"noise on the descriptor\\n")
    subprocess.run(["echo", "noise from a program"])
    return info(self)
session.Session.info = noisy
if __name__ == "__main__":
    from cuprum.cli import main
    sys.exit(main(["mcp"]))
"""


def environment():
    path = os.pathsep.join(p for p in (str(REPO), os.environ.get("PYTHONPATH")) if p)
    return dict(os.environ, PYTHONPATH=path, CUPRUM_JOBS="2")        # worker processes, as in real use


def test_stdio_only_carries_the_protocol(tmp_path):
    """The raw stream of a whole session: every line of stdout is a JSON-RPC message, whatever else writes there."""
    folder = copy_into(tmp_path, "strip", TOML)
    script = tmp_path / "noisy.py"
    script.write_text(NOISY)
    server = subprocess.Popen([sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=(tmp_path / "stderr").open("w"), env=environment(), text=True)
    lines, messages = [], []

    def send(**message):
        server.stdin.write(json.dumps(dict(message, jsonrpc="2.0")) + "\n")
        server.stdin.flush()

    def answer(number, tool=None, **arguments):
        if tool:
            send(id=number, method="tools/call", params={"name": tool, "arguments": arguments,
                                                          "_meta": {"progressToken": number}})
        while True:
            line = server.stdout.readline()
            assert line, (tmp_path / "stderr").read_text()
            lines.append(line)
            messages.append(json.loads(line))
            if messages[-1].get("id") == number:
                return messages[-1]["result"]
    watchdog = threading.Timer(240, server.kill)
    watchdog.start()
    try:
        send(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {},
                                                "clientInfo": {"name": "test", "version": "1"}})
        assert answer(1)["serverInfo"]["name"] == "cuprum"
        send(method="notifications/initialized")
        assert not answer(2, "open_project", path=str(folder)).get("isError")
        ran = json.loads(answer(3, "run_checks")["content"][0]["text"])
        assert ran["counts"]["pass"] > 0
        server.stdin.close()
        rest = server.stdout.read()
        assert server.wait(60) == 0
    finally:
        watchdog.cancel()
        server.kill()
    assert all(json.loads(line)["jsonrpc"] == "2.0" for line in lines + rest.splitlines())
    assert any(m.get("method") == "notifications/progress" for m in messages)
    errors = (tmp_path / "stderr").read_text()
    for text in ("noise from python", "noise without a newline", "noise on the descriptor", "noise from a program"):
        assert text in errors


def test_stdio_with_the_sdk_client(tmp_path):
    """`cuprum mcp PROJECT` as a client starts it."""
    folder = copy_into(tmp_path, "strip", TOML)
    params = StdioServerParameters(command=sys.executable, args=["-m", "cuprum", "mcp", str(folder)], env=environment())

    async def go():
        async with Client(params) as client:
            agent = Agent(client)
            assert (await agent.call("get_settings"))["project"] == "strip"
            ran = await agent.call("run_checks", only=["Current"])
            assert any("current.density" in line for line in ran["checks"])
    run_async(go())
