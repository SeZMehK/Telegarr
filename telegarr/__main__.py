import asyncio
import logging
import sys


def main():
    logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stdout)
    logging.getLogger("telegarr").setLevel(logging.INFO)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        from .service import run as job
    elif cmd == "setup":
        from .setup import setup as job
    elif cmd == "password":
        from .setup import password as job
    else:
        raise SystemExit("usage: python -m telegarr [run|setup|password]")
    try:
        asyncio.run(job())
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped.")


main()
