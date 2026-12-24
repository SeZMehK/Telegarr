import asyncio
import logging
import os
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
    elif cmd == "signin":
        from .signin import terminal as job
    else:
        raise SystemExit("usage: python -m telegarr [run|setup|password|signin]")
    try:
        again = asyncio.run(job())
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped.")
    if again:
        os.execv(sys.executable, [sys.executable, "-m", "telegarr", "run"])      # start over, in place


main()
