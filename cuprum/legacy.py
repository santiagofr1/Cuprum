"""The single-command forms of before the subcommands of cli.py, which scripts and people still use:
cuprum [PROJECT] [--port N] [--no-browser] [--run [--only LIST] [--skip LIST] [--quick] [--jobs N]] [--snapshot FILE]
[--resistance END END] [--list] [--validate] [--import-kipi FILE]. They do what the subcommands do, with the exit codes
they had: 1 for any problem."""
import argparse
import sys

from . import cli
from .project import SNAPSHOT
from .version import version_line


def _parser():
    ap = argparse.ArgumentParser(prog="cuprum", description="Checks a KiCad 10 project the way a bench test would.",
                                 epilog="These forms still work; see `cuprum --help` for the commands.")
    ap.add_argument("--version", action="version", version=version_line())
    ap.add_argument("project", nargs="?", help="project folder, or a .kicad_pro / .kicad_pcb / .cuprum snapshot (omit to pick one in the browser)")
    ap.add_argument("--port", type=int, default=cli.PORT, help="port (if busy, the next 20 are tried)")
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
    return ap


def _wrong(args):
    """What is wrong with the combination of options, or None."""
    if not args.run and (args.only is not None or args.skip is not None or args.quick or args.jobs is not None):
        return "--only, --skip, --quick and --jobs need --run"
    if args.jobs is not None and args.jobs < 1:
        return "--jobs must be 1 or more"
    if args.run and not args.project:
        return "--run needs a project (folder, .kicad_pro or .kicad_pcb)"
    if args.snapshot and (args.run or not args.project or not args.snapshot.endswith(SNAPSHOT)):
        return f"--snapshot needs a project and a file name that ends in {SNAPSHOT}, without --run"
    if args.resistance and (args.run or args.snapshot or not args.project):
        return "--resistance needs a project, without --run or --snapshot"
    if (args.list or args.validate) and (args.run or args.snapshot or args.resistance or args.list and args.validate
                                         or not args.project):
        return "--list and --validate need a project, one at a time, without --run, --snapshot or --resistance"
    if args.import_kipi and (args.run or args.snapshot or args.resistance or args.list or args.validate or not args.project):
        return "--import-kipi needs a project, without --run, --snapshot, --resistance, --list or --validate"


def _run(args):
    session = cli.open_session(args.project)
    if args.import_kipi:
        return cli.import_kipi(session, args.import_kipi)
    if args.list:
        return cli.list_board(session)
    if args.validate:
        return cli.validate(session)
    if args.snapshot:
        return cli.save_snapshot(session, args.snapshot)
    if args.resistance:
        return cli.resistance(session, *args.resistance)
    if args.run:
        return cli.run_checks(session, args.only, args.skip, cli.Mode.quick if args.quick else cli.Mode.full, args.jobs)
    return cli.serve(session, args.port, args.no_browser)


def main(argv):
    args = _parser().parse_args(argv)
    wrong = _wrong(args)
    if wrong:
        print(f"Cuprum: {wrong}", file=sys.stderr)
        return 1
    try:
        return min(_run(args), 1)
    except cli.Failure as e:
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1
