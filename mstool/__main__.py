import argparse
import sys

from . import config, ui
from .scanner import Scanner


def main():
    sys.stdout.reconfigure(errors="replace")  # old Windows consoles cannot print every skin name
    parser = argparse.ArgumentParser(prog="mstool")
    sub = parser.add_subparsers(dest="command")
    u = sub.add_parser("ui", help="open the web interface (default)")
    u.add_argument("--port", type=int, default=8765)
    u.add_argument("--no-open", action="store_true", help="do not open a browser tab")
    s = sub.add_parser("scan", help="watch the markets in the terminal")
    s.add_argument("--minutes", type=float, default=0, help="stop after this long")
    args = parser.parse_args()
    try:
        if args.command == "scan":
            try:
                Scanner().run(config.load(), args.minutes)
            except KeyboardInterrupt:
                pass
        else:
            ui.serve(getattr(args, "port", 8765), not getattr(args, "no_open", False))
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
