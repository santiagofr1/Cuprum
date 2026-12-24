"""The command line: one subcommand per action of the Session API (`cuprum run PROJECT`, ...). The old single-command
forms (`cuprum PROJECT --run`) are still read, by legacy.py.

Exit codes: 0 done and nothing to report; 1 the board or cuprum.toml has problems (`run`: findings at or above
--fail-on; `validate`, `import-kipi`, `import-datasheets`: errors in the file); 2 the command could not be carried out (wrong usage, a project
that cannot be read, a file that cannot be written); 130 interrupted."""
import contextlib
import json
import logging
import os
import queue
import re
import sys
import time
import webbrowser
from enum import Enum
from pathlib import Path
from typing import Annotated, List, Optional

import typer

from . import log as session_log
from .project import SNAPSHOT, ProjectError
from .version import version_line

OK, FINDINGS, ERROR, INTERRUPTED = 0, 1, 2, 130
PORT = 8765
log = logging.getLogger("cuprum.cli")


class Failure(Exception):
    """The command cannot be carried out; the message is for the user."""


class Mode(str, Enum):
    full = "full"
    quick = "quick"


class Format(str, Enum):
    text = "text"
    json = "json"
    sarif = "sarif"
    junit = "junit"


class Table(str, Enum):
    findings = "findings"
    vias = "vias"
    drops = "drops"
    temperatures = "temperatures"


class FailOn(str, Enum):
    warn = "warn"
    fail = "fail"


# ---------------------------------------------------------------- the actions
def open_session(path=None):
    """A session on `path` (the board is not read yet), or an empty one."""
    from .session import Session
    if not path:
        return Session()
    try:
        return Session.open(path, load=False)
    except ProjectError as e:
        raise Failure(str(e)) from None


@contextlib.contextmanager
def _loading(session, doing="load"):
    """Whatever reading the board raises, as a message."""
    try:
        yield
    except Failure:
        raise
    except Exception as e:
        raise Failure(f"could not {doing} {session.project.pcb}: {e}") from None


@contextlib.contextmanager
def only_document():
    """While this is open, whatever Python, a library or a program it starts writes to stdout goes to stderr: stdout is
    left for the document of a machine format."""
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def _writable(path):
    """Said before a long run, not after it."""
    if path and (not Path(path).resolve().parent.is_dir() or Path(path).is_dir()):
        raise Failure(f"cannot write {path}: not a file in an existing folder")


def _write(path, text):
    """The document to the file `path`, or to stdout."""
    if not path:
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    try:
        Path(path).write_text(text, encoding="utf-8")
    except OSError as e:
        raise Failure(f"cannot write {path}: {e}") from None


def serve(session, port=PORT, no_browser=False, reuse=False):
    """The web interface, until Ctrl-C. With `reuse`, a server that already has the project open is used instead."""
    from . import instances
    project = session.project
    if reuse and project:
        url = instances.find(project)
        if url:
            print(f"Cuprum is already open: {url}", flush=True)
            if not no_browser:
                webbrowser.open(url)
            return OK
    from .api.http import make_server
    if project:
        with _loading(session):
            session.open_project(project, remember=True)
    try:
        server = make_server(session, port)
    except (ValueError, OSError) as e:  # CUPRUM_TOKEN, no free port
        raise Failure(str(e)) from None
    print(f"Cuprum: {server.url}", flush=True)      # the only place the token is shown
    log.info("serving on port %d", server.server_address[1])
    findable = contextlib.nullcontext() if os.environ.get("CUPRUM_BIND") else \
        instances.registered(server.server_address[1], server.token, server.key)        # nobody looks into a container
    try:
        with findable:
            if not no_browser:
                webbrowser.open(server.url)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return OK


def _deliver(session, results, fmt, output):
    """One line per check, or the run in `fmt`, to `output` or stdout. Returns the text when it is not written yet."""
    from .runner import format_line
    run = session.results(results["id"])
    where = [f"Results: {run.folder}", f"Report: {run.report_path}"]
    if fmt == Format.text:
        return "".join(line + "\n" for line in [format_line(row) for row in results["checks"]] + where)
    text = run.export(Format(fmt).value)
    print(*where, sep="\n", file=sys.stderr)
    return text


def _watch(session, selected, mode, jobs, fmt, output):
    """Run now and again at every save, until Ctrl-C (which exits 0)."""
    started = queue.Queue()
    with _loading(session):
        watcher = session.watch(mode, selected, jobs, run_now=True, on_run=started.put, on_error=started.put)
    print(f"Watching {len(watcher.files)} files for saves ({mode} run). Ctrl-C to stop.", file=sys.stderr, flush=True)
    job = None
    try:
        while True:
            try:
                job = started.get(timeout=0.2)
            except queue.Empty:
                continue
            if isinstance(job, str):
                print(f"Cuprum: {job}", file=sys.stderr, flush=True)
                continue
            try:
                results = job.wait()
                if results is None:
                    continue
                _write(output, _deliver(session, results, fmt, output))
            except Exception as e:                  # a board saved half done, a full disk: the next save may be fine
                print(f"Cuprum: {e}", file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        session.unwatch()
        job = session.job
        if job is not None:
            job.cancel()
            with contextlib.suppress(Exception):
                job.wait()
        return OK


def run_checks(session, only=None, skip=None, mode=None, jobs=None, fmt=Format.text, output=None, fail_on=FailOn.fail,
               watch=False):
    """Run the selected checks, write the results and print them: one line per check, or the run in `fmt`. With `watch`,
    again after every save; `mode` is then quick unless given."""
    mode = Mode(mode or (Mode.quick if watch else Mode.full))
    if watch and fmt != Format.text and not output:
        raise Failure(f"--watch with --format {Format(fmt).value} needs -o FILE, which each run writes again")
    _writable(output)
    try:
        selected = session.select(only, skip)
    except ValueError as e:
        raise Failure(str(e)) from None
    if watch:
        with only_document():
            with _loading(session):
                session.load(cache=True)
        return _watch(session, selected if only or skip else None, mode.value, jobs, fmt, output)
    with only_document():
        with _loading(session):
            session.load(cache=True)
        try:
            job = session.run(selected, mode.value, jobs)
            try:
                results = job.wait()
            except KeyboardInterrupt:
                job.cancel()
                job.wait()
                raise
        except (RuntimeError, ValueError, OSError) as e:
            raise Failure(str(e)) from None
        text = _deliver(session, results, fmt, output)
    _write(output, text)
    untrusted = sum(bool((r.get("data") or {}).get("untrusted")) for r in results["checks"])
    if untrusted:
        print(f"Cuprum: {untrusted} rule{'s' if untrusted > 1 else ''} of this project did not run: not trusted. "
              "Read and trust them with: cuprum trust PROJECT", file=sys.stderr)
    counts = results["counts"]
    return FINDINGS if counts["fail"] or (fail_on == FailOn.warn and counts["warn"]) else OK


def trust_rules(session, yes=False, revoke=False):
    """Show the rule files of the project and, after the person says so, trust them."""
    from . import trust
    if revoke:
        session.untrust_rules()
        print("These rules are no longer trusted.")
        return OK
    found = session.rules()
    if not found["files"] and not found["problem"]:
        raise Failure(f"there are no rules in {found['folder']}/ of this project")
    for f in found["files"]:
        print(f"===== {found['folder']}/{f['name']} =====\n{f['text'].rstrip()}")
    if found["problem"]:
        raise Failure(f"these rules cannot be trusted: {found['problem']}")
    print(f"===== sha256 {found['digest']} =====")
    if found["trusted"]:
        print("These rules are trusted already.")
        return OK
    print("These files are programs: trusted, they can do anything you can do on this computer.")
    if not yes:
        if not sys.stdin.isatty():
            raise Failure("not a terminal: pass --yes once you have read the files")
        if input("Run them in this project from now on? [y/N] ").strip().lower() not in ("y", "yes"):
            raise Failure("not trusted")
    try:
        session.trust_rules(found["digest"])
    except Exception as e:
        raise Failure(str(e)) from None
    print("Trusted. A change to any of these files asks again.")
    return OK


def save_snapshot(session, path):
    with _loading(session, "save a snapshot of"):
        session.snapshot(path)
    print(f"Snapshot: {path}")
    return OK


def build_report(session, output=None, pdf=False):
    """The HTML report of the last run: its path, or a copy in `output`. With `pdf`, the report printed to a PDF."""
    from .results import NoResults
    _writable(output)
    try:
        run = session.results()
    except NoResults as e:
        raise Failure(f"{e}: run the checks first") from None
    with only_document():
        with _loading(session, "build the report of"):
            text = session.report()
    if not output and not run.report_path.is_file():
        raise Failure("this run of an older version has no folder: give -o FILE")
    if pdf:
        from .report import NoBrowser, write_pdf
        output = output or str(run.report_path.with_suffix(".pdf"))
        try:
            write_pdf(text, output)
        except NoBrowser as e:
            raise Failure(str(e)) from None
    elif output:
        _write(output, text)
    print(f"Report: {output or run.report_path}")
    return OK


def export_table(session, table, output=None):
    """A table of the last run as CSV, to `output` or stdout."""
    from .export import NoTable
    from .results import NoResults
    _writable(output)
    try:
        text = session.results().table(table)
    except NoResults as e:
        raise Failure(f"{e}: run the checks first") from None
    except NoTable as e:
        raise Failure(str(e)) from None
    _write(output, text)
    return OK


def resistance(session, a, b):
    """Print the resistance between two ends of a net."""
    try:
        session.load(cache=True)
        found = session.resistance(a, b, maps=False)
    except ValueError as e:
        raise Failure(str(e)) from None
    except Exception as e:  # a board that cannot be read
        raise Failure(f"could not load {session.project.pcb}: {e}") from None
    mohm = f"{found['ohms'] * 1000:.4g}"
    print(f"{found['a']['label']} to {found['b']['label']} on {found['net']}: {mohm} mohm ({mohm} mV at 1 A)")
    return OK


def calibrate_board(session, emissivity, write):
    """Fit the thermal model to the measured temperatures of cuprum.toml and print it; `write` keeps it there."""
    from . import calibrate
    from .runner import make_context
    try:
        session.load(cache=True)
        ctx = make_context(session.project, session.state.run_input())
        found = calibrate.fit(ctx, emissivity)
    except ValueError as e:
        raise Failure(str(e)) from None
    except Exception as e:  # a board that cannot be read
        raise Failure(f"could not load {session.project.pcb}: {e}") from None
    print(f"{'measurement':<20} {'measured':>9} {'before':>9} {'fitted':>9}  (°C)")
    for r in found["rows"]:
        print(f"{r['name']:<20} {r['measured_c']:>9.1f} {r['before_c']:>9.1f} {r['after_c']:>9.1f}")
    print(f"rms difference: {found['rms_before_k']:.2f} K before, {found['rms_after_k']:.2f} K fitted")
    print(f"convection_factor = {found['convection_factor']:.3f}, emissivity = {found['emissivity']:.3f}"
          f" (fitted: {', '.join(found['fitted'])})")
    for problem in found["problems"]:
        print(f"not to be trusted: {problem}")
    if found["problems"]:
        return FINDINGS
    if write:
        try:
            calibrate.write(session.project, found)
        except (ValueError, OSError) as e:
            raise Failure(str(e)) from None
        print("written to cuprum.toml as proposed values")
    else:
        print("nothing written (--write keeps it in cuprum.toml)")
    return OK


def list_board(session):
    """The board as JSON. Writes nothing."""
    with only_document():
        with _loading(session):
            found = session.list_board()
    _write(None, json.dumps(found, indent=1, ensure_ascii=False) + "\n")
    return OK


def validate(session):
    """Check cuprum.toml against the schema and the board. Writes nothing."""
    from . import agents
    with _loading(session):
        result = session.validate()
    print(agents.report(result))
    return FINDINGS if result["errors"] or result["power_tree_errors"] else OK


def import_kipi(session, path):
    """Translate a KiPI setup into cuprum.toml, then validate it."""
    from . import agents, kipi
    try:
        result = session.import_kipi(path)
        check = session.validate()
    except kipi.KipiError as e:
        raise Failure(str(e)) from None
    except Exception as e:  # a board that cannot be read
        raise Failure(f"could not import into {session.project.pcb}: {e}") from None
    print(kipi.report(result))
    print(agents.report(check))
    return FINDINGS if check["errors"] or check["power_tree_errors"] else OK


def import_datasheets(session, folder=None):
    """Write the ratings of the datasheet extractions into cuprum.toml, then validate it."""
    from . import agents, datasheets
    try:
        result = session.import_datasheets(folder)
        check = session.validate()
    except datasheets.DatasheetError as e:
        raise Failure(str(e)) from None
    except Exception as e:  # a board that cannot be read
        raise Failure(f"could not import into {session.project.pcb}: {e}") from None
    print(datasheets.report(result))
    print(agents.report(check))
    return FINDINGS if check["errors"] or check["power_tree_errors"] else OK


def make_bug_report(session, output=None, board=False):
    """The zip to attach to a bug report."""
    from . import bug_report
    if board and not session.project:
        raise Failure("--board needs a PROJECT")
    output = output or bug_report.file_name()
    _writable(output)
    try:
        with only_document():
            names = session.bug_report(output, board)
    except Exception as e:
        raise Failure(f"could not make the bug report: {e}") from None
    print(f"Bug report: {output}")
    print("".join(f"  {n}\n" for n in names), end="")
    if board:
        print(f"Warning: {bug_report.BOARD_WARNING}")
    print(f"{bug_report.REVIEW}\nAttach it to an issue: {bug_report.ISSUES}")
    return OK


def failed(e):
    log.error("%s", e)
    print(f"Cuprum: {e}", file=sys.stderr)


# ---------------------------------------------------------------- the subcommands
HELP = """Checks a KiCad 10 project the way a bench test would.

PROJECT is a project folder, or a .kicad_pro / .kicad_pcb / .cuprum snapshot. Without a command, `cuprum [PROJECT]`
opens the web interface.

Exit codes: 0 done; 1 the board or cuprum.toml has problems; 2 wrong usage, or the command could not be carried out."""

app = typer.Typer(help=HELP, add_completion=False, rich_markup_mode=None, pretty_exceptions_enable=False,
                  context_settings={"help_option_names": ["-h", "--help"]})

Project = Annotated[str, typer.Argument(metavar="PROJECT", help="project folder, .kicad_pro, .kicad_pcb or .cuprum snapshot")]
Output = Annotated[Optional[str], typer.Option("--output", "-o", metavar="FILE", help="write it to FILE instead")]


def _do(action, *args):
    """Run an action and leave with its exit code."""
    try:
        code = action(*args)
    except Failure as e:
        failed(e)
        code = ERROR
    except KeyboardInterrupt:
        code = INTERRUPTED
    raise typer.Exit(code)


def _with_project(action, project, *args):
    _do(lambda: action(open_session(project), *args))


@app.command("open")
def open_command(project: Annotated[Optional[str], typer.Argument(metavar="[PROJECT]", help="omit to pick one in the browser")] = None,
                 port: Annotated[int, typer.Option(help="if busy, the next 20 are tried")] = PORT,
                 no_browser: Annotated[bool, typer.Option("--no-browser", help="do not open the browser")] = False,
                 reuse: Annotated[bool, typer.Option("--reuse", help="if Cuprum already has PROJECT open, show that one")] = False):
    """Open the web interface."""
    _with_project(serve, project, port, no_browser, reuse)


@app.command("run")
def run_command(project: Project,
                mode: Annotated[Optional[Mode], typer.Option(help="quick: only the checks that take no time, without the solvers and kicad-cli "
                               "(default: full, quick with --watch)")] = None,
                only: Annotated[Optional[List[str]], typer.Option(metavar="LIST", help="only these groups or check ids (comma separated)")] = None,
                skip: Annotated[Optional[List[str]], typer.Option(metavar="LIST", help="leave out these groups or check ids")] = None,
                jobs: Annotated[Optional[int], typer.Option(min=1, help="worker processes (default: what the cores and memory allow; 1 = none)")] = None,
                fmt: Annotated[Format, typer.Option("--format", help="what is printed; all but text print only that document on stdout")] = Format.text,
                output: Output = None,
                fail_on: Annotated[FailOn, typer.Option("--fail-on", help="exit 1 from this status on")] = FailOn.fail,
                watch: Annotated[bool, typer.Option("--watch", help="run again after every save of the board or schematic, until Ctrl-C")] = False):
    """Run the checks, write the results and the report."""
    _with_project(run_checks, project, only, skip, mode, jobs, fmt, output, fail_on, watch)


@app.command("calibrate")
def calibrate_command(project: Project,
                      emissivity: Annotated[bool, typer.Option("--emissivity", help="fit the emissivity too (needs points at "
                                            "different temperatures)")] = False,
                      write: Annotated[bool, typer.Option("--write", help="keep the fit in cuprum.toml, marked as proposed")] = False):
    """Fit the thermal model to temperatures measured on the board ([measurements])."""
    _with_project(calibrate_board, project, emissivity, write)


@app.command("trust")
def trust_command(project: Project,
                  yes: Annotated[bool, typer.Option("--yes", help="do not ask; for a script of yours, after reading the files")] = False,
                  revoke: Annotated[bool, typer.Option("--revoke", help="stop trusting them")] = False):
    """Show the rules of a project (cuprum_rules/*.py) and trust them, so that runs execute them."""
    _with_project(trust_rules, project, yes, revoke)


@app.command("snapshot")
def snapshot_command(project: Project,
                     output: Annotated[str, typer.Option("--output", "-o", metavar=f"FILE{SNAPSHOT}", help="the file to write")]):
    """Save what Cuprum reads from the project in one file, which opens without KiCad."""
    def action():
        if not output.endswith(SNAPSHOT):
            raise Failure(f"a snapshot file name ends in {SNAPSHOT}")
        return save_snapshot(open_session(project), output)
    _do(action)


@app.command("report")
def report_command(project: Project, output: Output = None,
                   pdf: Annotated[bool, typer.Option("--pdf", help="print it to a PDF (needs Playwright), by default report.pdf beside it")] = False):
    """The HTML report of the last run."""
    _with_project(build_report, project, output, pdf)


@app.command("export")
def export_command(project: Project,
                   table: Annotated[Table, typer.Argument(metavar="TABLE", help="findings, vias, drops or temperatures")],
                   output: Output = None):
    """A table of the last run as CSV."""
    _with_project(export_table, project, table.value, output)


@app.command("resistance")
def resistance_command(project: Project,
                       a: Annotated[str, typer.Argument(metavar="END", help="a pad REF.NUM or a point x,y,layer")],
                       b: Annotated[str, typer.Argument(metavar="END")]):
    """Resistance of the copper between two ends of a net."""
    _with_project(resistance, project, a, b)


@app.command("list")
def list_command(project: Project):
    """Print the nets, their pads, the parts and the inferred values as JSON."""
    _with_project(list_board, project)


@app.command("validate")
def validate_command(project: Project):
    """Check cuprum.toml against the schema and the board; writes nothing."""
    _with_project(validate, project)


@app.command("import-kipi")
def import_kipi_command(project: Project,
                        setup: Annotated[str, typer.Argument(metavar="FILE", help="<board>.kipi-setup.yml")]):
    """Add the power tree of a KiPI setup to cuprum.toml, marked as proposed."""
    _with_project(import_kipi, project, setup)


@app.command("import-datasheets")
def import_datasheets_command(project: Project,
                              folder: Annotated[Optional[str], typer.Option(
                                  "--dir", metavar="DIR", help="extractions; default: <project>/datasheets/extracted")] = None):
    """Add part ratings from kicad-happy datasheet extractions to cuprum.toml, marked as proposed with their source."""
    _with_project(import_datasheets, project, folder)


@app.command("bug-report")
def bug_report_command(project: Annotated[Optional[str], typer.Argument(metavar="[PROJECT]", help="adds its cuprum.toml")] = None,
                       output: Output = None,
                       board: Annotated[bool, typer.Option("--board", help="add the board snapshot, which holds your design")] = False):
    """Zip the logs, versions and settings to attach to a bug report."""
    _do(lambda: make_bug_report(open_session(project), output, board))


plugin = typer.Typer(help="The KiCad plugin: a \"Check with Cuprum\" button in the PCB editor.", add_completion=False,
                     rich_markup_mode=None, no_args_is_help=True)
app.add_typer(plugin, name="plugin")


def install_plugin(folder=None):
    from . import kicad_install
    try:
        path = kicad_install.install(folder)
    except (OSError, ValueError) as e:
        raise Failure(str(e)) from None
    print(f"Plugin installed: {path}\n{kicad_install.NEXT}")
    return OK


@plugin.command("install")
def plugin_install_command(folder: Annotated[Optional[str], typer.Option("--dir", metavar="FOLDER",
                                             help="KiCad's plugins folder (default: that of KiCad 10 for this user)")] = None):
    """Install it into KiCad, set to run this Cuprum."""
    _do(install_plugin, folder)


@app.command("mcp")
def mcp_command(project: Annotated[Optional[str], typer.Argument(metavar="[PROJECT]", help="open it at start; "
                                   "without it the client calls open_project")] = None):
    """Serve the MCP protocol on stdin and stdout, for an agent such as Claude Code."""
    def action():
        with only_document():                       # an import or the first read of the project must not write there
            from .api import mcp
            session = open_session(project)
        mcp.serve(session)
        return OK
    _do(action)


@app.callback(invoke_without_command=True)
def _root(version: Annotated[bool, typer.Option("--version", help="show the version and exit")] = False):
    if version:
        print(version_line())
        raise typer.Exit(OK)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else [str(a) for a in argv]
    argv = [" " + a if re.match(r"-[\d.]+,", a) else a for a in argv]      # a point with a negative x is not an option
    session_log.start()
    log.info("command: cuprum %s", " ".join(_logged(a) for a in argv))
    started = time.monotonic()
    try:
        code = _main(argv)
    except SystemExit as e:                                               # argparse of the old forms
        log.info("exit %s", e.code)
        raise
    except Exception:
        log.exception("unexpected error")
        raise
    log.info("exit %s after %.2f s", code, time.monotonic() - started)
    return code


def _logged(arg):
    """An argument as the log keeps it: a path only by the name of the file."""
    option, eq, value = arg.partition("=") if arg.startswith("--") else ("", "", arg)
    if "/" in value or os.sep in value or os.path.exists(value):
        value = ".../" + Path(value).resolve().name
    return option + eq + value


def _main(argv):
    command = typer.main.get_command(app)
    if argv and (argv[0] in command.commands or argv[0] in ("-h", "--help")):
        try:
            command.main(args=argv, prog_name="cuprum")
        except SystemExit as e:
            return e.code or OK
    from . import legacy
    return legacy.main(argv)
