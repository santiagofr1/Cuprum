"""Command line entry point: python -m cuprum [project] [--port N] [--no-browser] [--run [--only LIST] [--skip LIST] [--quick] [--jobs N]] [--snapshot FILE] [--resistance END END]
[--list] [--validate] [--import-kipi FILE]."""
import argparse
import json
import re
import sys
import webbrowser

from .project import SNAPSHOT, ProjectError
from .version import version_line


def run_headless(session, only=None, skip=None, quick=False, jobs=None):
    """Load, run the selected checks, print one line per check and write the results. Exit 1 on any FAIL."""
    from .runner import format_line
    try:
        selected = session.select(only, skip)
    except ValueError as e:
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1
    try:
        session.load(cache=True)
    except Exception as e:
        print(f"Cuprum: could not load {session.project.pcb}: {e}", file=sys.stderr)
        return 1
    try:
        job = session.run(selected, "quick" if quick else "full", jobs)
        try:
            results = job.wait()
        except KeyboardInterrupt:
            job.cancel()
            job.wait()
            raise
    except (RuntimeError, ValueError) as e:
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1
    for row in results["checks"]:
        print(format_line(row), flush=True)
    run = session.results(results["id"])
    print(f"Results: {run.folder}")
    print(f"Report: {run.report_path}")
    return 1 if results["counts"]["fail"] else 0


def save_snapshot(session, path):
    try:
        session.snapshot(path)
    except Exception as e:
        print(f"Cuprum: could not save a snapshot of {session.project.pcb}: {e}", file=sys.stderr)
        return 1
    print(f"Snapshot: {path}")
    return 0


def run_resistance(session, a, b):
    """Print the resistance between two ends of a net. Exit 1 when it cannot be worked out."""
    try:
        session.load(cache=True)
        found = session.resistance(a, b, maps=False)
    except ValueError as e:
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # a board that cannot be read
        print(f"Cuprum: could not load {session.project.pcb}: {e}", file=sys.stderr)
        return 1
    mohm = f"{found['ohms'] * 1000:.4g}"
    print(f"{found['a']['label']} to {found['b']['label']} on {found['net']}: {mohm} mohm ({mohm} mV at 1 A)")
    return 0


def run_agent(session, listing):
    """--list: the board as JSON. --validate: check the toml; exit 1 with the errors by path. Neither writes anything."""
    from . import agents
    try:
        if listing:
            print(json.dumps(session.list_board(), indent=1, ensure_ascii=False))
            return 0
        result = session.validate()
    except Exception as e:  # a board that cannot be read
        print(f"Cuprum: could not load {session.project.pcb}: {e}", file=sys.stderr)
        return 1
    print(agents.report(result))
    return 1 if result["errors"] or result["power_tree_errors"] else 0


def run_import(session, path):
    """--import-kipi: translate a KiPI setup into cuprum.toml, then validate it. Exit 1 when either has errors."""
    from . import agents, kipi
    try:
        result = session.import_kipi(path)
        check = session.validate()
    except kipi.KipiError as e:
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # a board that cannot be read
        print(f"Cuprum: could not import into {session.project.pcb}: {e}", file=sys.stderr)
        return 1
    print(kipi.report(result))
    print(agents.report(check))
    return 1 if check["errors"] or check["power_tree_errors"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cuprum", description="Checks a KiCad 10 project the way a bench test would.")
    ap.add_argument("--version", action="version", version=version_line())
    ap.add_argument("project", nargs="?", help="project folder, or a .kicad_pro / .kicad_pcb / .cuprum snapshot (omit to pick one in the browser)")
    ap.add_argument("--port", type=int, default=8765, help="port (if busy, the next 20 are tried)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    ap.add_argument("--run", action="store_true", help="headless: run the selected checks and write the results")
    ap.add_argument("--only", action="append", metavar="LIST", help="with --run: only these groups or check ids (comma separated)")
    ap.add_argument("--skip", action="append", metavar="LIST", help="with --run: leave out these groups or check ids")
    ap.add_argument("--quick", action="store_true", help="with --run: only the checks that take no time, without the solvers and kicad-cli")
    ap.add_argument("--jobs", type=int, metavar="N", help="with --run: worker processes (default: what the cores and the memory allow; 1 = none)")
    ap.add_argument("--snapshot", metavar="FILE.cuprum", help="save what Cuprum reads from the project in one file, which opens without KiCad")
    ap.add_argument("--resistance", nargs=2, metavar="END",
                    help="print the resistance between two ends of a net, each a pad REF.NUM or a point x,y,layer")
    ap.add_argument("--list", action="store_true", help="print the nets, their pads, the parts and the inferred values as JSON")
    ap.add_argument("--validate", action="store_true", help="check cuprum.toml against the schema and the board; writes nothing")
    ap.add_argument("--import-kipi", metavar="FILE",
                    help="add to cuprum.toml the power tree of a KiPI setup (<board>.kipi-setup.yml), marked as proposed")
    # a point with a negative x is not an option
    args = ap.parse_args([" " + a if re.match(r"-[\d.]+,", a) else a for a in (sys.argv[1:] if argv is None else argv)])

    if not args.run and (args.only is not None or args.skip is not None or args.quick or args.jobs is not None):
        print("Cuprum: --only, --skip, --quick and --jobs need --run", file=sys.stderr)
        return 1
    if args.jobs is not None and args.jobs < 1:
        print("Cuprum: --jobs must be 1 or more", file=sys.stderr)
        return 1

    if args.run and not args.project:
        print("Cuprum: --run needs a project (folder, .kicad_pro or .kicad_pcb)", file=sys.stderr)
        return 1
    if args.snapshot and (args.run or not args.project or not args.snapshot.endswith(SNAPSHOT)):
        print(f"Cuprum: --snapshot needs a project and a file name that ends in {SNAPSHOT}, without --run", file=sys.stderr)
        return 1
    if args.resistance and (args.run or args.snapshot or not args.project):
        print("Cuprum: --resistance needs a project, without --run or --snapshot", file=sys.stderr)
        return 1
    if (args.list or args.validate) and (args.run or args.snapshot or args.resistance or args.list and args.validate
                                         or not args.project):
        print("Cuprum: --list and --validate need a project, one at a time, without --run, --snapshot or --resistance",
              file=sys.stderr)
        return 1
    if args.import_kipi and (args.run or args.snapshot or args.resistance or args.list or args.validate or not args.project):
        print("Cuprum: --import-kipi needs a project, without --run, --snapshot, --resistance, --list or --validate", file=sys.stderr)
        return 1
    from .session import Session
    session = Session()
    if args.project:
        try:
            session = Session.open(args.project, load=False)
        except ProjectError as e:
            print(f"Cuprum: {e}", file=sys.stderr)
            return 1
    if args.import_kipi:
        return run_import(session, args.import_kipi)
    if args.list or args.validate:
        return run_agent(session, args.list)
    if args.snapshot:
        return save_snapshot(session, args.snapshot)
    if args.resistance:
        return run_resistance(session, *args.resistance)
    if args.run:
        return run_headless(session, args.only, args.skip, args.quick, args.jobs)

    from .api.http import make_server
    project = session.project
    if project:
        try:
            session.open_project(project, remember=True)
        except Exception as e:  # a board that cannot be read
            print(f"Cuprum: could not load {project.pcb}: {e}", file=sys.stderr)
            return 1
    try:
        server = make_server(session, args.port)
    except ValueError as e:  # CUPRUM_TOKEN
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1
    print(f"Cuprum: {server.url}", flush=True)      # the only place the token is shown
    if not args.no_browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
