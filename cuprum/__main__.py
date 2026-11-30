"""Command line entry point: python -m cuprum <project> [--port N] [--no-browser] [--run]."""
import argparse
import sys
import webbrowser

from .project import ProjectError, find_project


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cuprum", description="Revisa un proyecto KiCad 10 como lo haria un banco de pruebas.")
    ap.add_argument("project", help="carpeta del proyecto, o un .kicad_pro / .kicad_pcb")
    ap.add_argument("--port", type=int, default=8765, help="puerto (si esta ocupado se prueban los 20 siguientes)")
    ap.add_argument("--no-browser", action="store_true", help="no abrir el navegador")
    ap.add_argument("--run", action="store_true", help="modo sin interfaz: corre los chequeos y escribe el informe")
    args = ap.parse_args(argv)

    if args.run:
        print("not implemented yet", file=sys.stderr)
        return 2
    try:
        project = find_project(args.project)
    except ProjectError as e:
        print(f"Cuprum: {e}", file=sys.stderr)
        return 1

    from .server import BoardStore, make_server
    store = BoardStore(project)
    try:
        store.load()
    except Exception as e:  # pcbnew raises plain RuntimeError/IOError
        print(f"Cuprum: no se pudo cargar {project.pcb}: {e}", file=sys.stderr)
        return 1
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
