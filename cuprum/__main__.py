"""Command line entry point: python -m cuprum [project] [--port N] [--no-browser] [--run]."""
import argparse
import sys
import webbrowser

from .project import ProjectError, find_project


def run_headless(project):
    """Load, run every check, print one line per check and write the results. Exit 1 on any FAIL."""
    from .board import board_facts, load_board
    from .config import results_dir
    from .infer import infer
    from .runner import RunInput, format_line, run_all
    from .schematic import load_netlist
    try:
        board = load_board(project.pcb)
    except Exception as e:
        print(f"Cuprum: could not load {project.pcb}: {e}", file=sys.stderr)
        return 1
    facts = board_facts(project, board)
    netlist = load_netlist(project)
    results = run_all(project, RunInput(board, facts, netlist, infer(project, facts, netlist)),
                      lambda kind, data: None)
    for row in results["checks"]:
        print(format_line(row), flush=True)
    print(f"Results: {results_dir(project) / 'latest.json'}")
    print(f"Report: {results_dir(project) / 'report.html'}")
    return 1 if results["counts"]["fail"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cuprum", description="Checks a KiCad 10 project the way a bench test would.")
    ap.add_argument("project", nargs="?", help="project folder, or a .kicad_pro / .kicad_pcb (omit to pick one in the browser)")
    ap.add_argument("--port", type=int, default=8765, help="port (if busy, the next 20 are tried)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    ap.add_argument("--run", action="store_true", help="headless: run every check and write the results")
    args = ap.parse_args(argv)

    if args.run and not args.project:
        print("Cuprum: --run needs a project (folder, .kicad_pro or .kicad_pcb)", file=sys.stderr)
        return 1
    project = None
    if args.project:
        try:
            project = find_project(args.project)
        except ProjectError as e:
            print(f"Cuprum: {e}", file=sys.stderr)
            return 1
    if args.run:
        return run_headless(project)

    from . import picker
    from .server import BoardStore, make_server
    store = BoardStore(project)
    try:
        store.load()
    except Exception as e:  # pcbnew raises plain RuntimeError/IOError
        print(f"Cuprum: could not load {project.pcb}: {e}", file=sys.stderr)
        return 1
    if project:
        picker.recent_add(project.name, project.pro or project.pcb, project.dir)
    server = make_server(store, args.port)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"Cuprum: {url}", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
