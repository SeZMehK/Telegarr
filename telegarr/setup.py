"""Interactive setup: asks for settings, checks them, and signs in to Telegram."""
import getpass
import os
import urllib.error
from pathlib import Path

from .arr import Arr
from .config import CONFIG, INCOMING, MARKER, load_config, write_private
from .telegram import find_channel, make_client


def ask(prompt, old=None, secret=False, optional=False):
    hint = f" [{'keep current' if secret else old}]" if old else ""
    while True:
        v = (getpass.getpass if secret else input)(f"{prompt}{hint}: ").strip() or old
        if v or optional:
            return v or ""


def yes(prompt, default):
    v = input(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return v.startswith("y") if v else default


def prepare_folder(path):
    """Create the last level only: a missing parent usually means the storage isn't mounted."""
    p = Path(path)
    if not p.is_absolute():
        return "that isn't a full path (it should start with /)"
    if not p.parent.is_dir():
        return f"{p.parent} doesn't exist. Is the storage mounted?"
    try:
        p.mkdir(exist_ok=True)
        (p / INCOMING).mkdir(exist_ok=True)
        probe = p / INCOMING / "write-test"
        probe.write_text("ok")
        probe.unlink()
        (p / MARKER).write_text("Telegarr checks for this file to know the storage is mounted. Keep it.\n")
    except OSError as e:
        return f"can't write there: {e}"
    return None


def ask_folder(prompt, old):
    while True:
        path = ask(prompt, old).rstrip("/")
        problem = prepare_folder(path)
        if not problem:
            print("  OK: writable")
            return path
        print(f"  Problem: {problem}")


def ask_app(cfg, name, what):
    k = name.lower()
    print(f"\n--- {name} ({what}) ---")
    if not yes(f"Use {name}?", True):
        for f in ("url", "key", "local_dir", "app_dir"):
            cfg.pop(f"{k}_{f}", None)
        return
    while True:
        url = ask(f"{name} address, like http://192.0.2.10:{7878 if k == 'radarr' else 8989}", cfg.get(f"{k}_url"))
        if "://" not in url:
            url = "http://" + url
        key = ask(f"{name} API key, from Settings > General (hidden as you type)", cfg.get(f"{k}_key"), secret=True)
        app = Arr(name, url, key)
        try:
            status = app.call("GET", "system/status", timeout=15)
            if status.get("appName") != name:
                print(f"  That's {status.get('appName')}, not {name}. Try again.")
                continue
            break
        except urllib.error.HTTPError as e:
            print(f"  {name} answered with error {e.code}" + (": wrong API key." if e.code == 401 else "."))
        except (OSError, ValueError) as e:
            print(f"  Couldn't reach {name}: {e}")
    print(f"  OK: {name} {status.get('version')}")
    print(f"Use a folder just for Telegarr, not one of your {name} library folders.")
    local = ask_folder(f"Download folder for {what}", cfg.get(f"{k}_local_dir"))
    seen = ask(f"The same folder as {name} sees it", cfg.get(f"{k}_app_dir") or local).rstrip("/")
    cfg.update({f"{k}_url": app.url, f"{k}_key": key, f"{k}_local_dir": local, f"{k}_app_dir": seen})
    try:
        parent, leaf = os.path.split(seen)
        listing = app.call("GET", "filesystem?" + urlencode_path(parent), timeout=30)
        if leaf not in [d.get("name") for d in listing.get("directories") or []]:
            print(f"  Warning: {name} doesn't see {seen}. Imports will fail until it does.")
        else:
            print(f"  OK: {name} sees it too")
    except (OSError, ValueError):
        print(f"  Couldn't check whether {name} sees that folder.")


def urlencode_path(path):
    from urllib.parse import urlencode
    return urlencode({"path": path.rstrip("/") + "/", "includeFiles": "false"})


async def setup():
    os.umask(0o007)
    cfg = load_config()
    ask_app(cfg, "Radarr", "movies")
    ask_app(cfg, "Sonarr", "TV episodes")
    if not (cfg.get("radarr_url") or cfg.get("sonarr_url")):
        raise SystemExit("Telegarr needs at least one of Radarr or Sonarr.")

    print("\n--- Telegram ---")
    print("Get your own api_id and api_hash at https://my.telegram.org (API development tools).")
    while True:
        api_id = str(ask("api_id", cfg.get("api_id")))
        if api_id.isdigit():
            break
        print("  That should be a number.")
    cfg["api_id"] = api_id
    cfg["api_hash"] = ask("api_hash (hidden as you type)", cfg.get("api_hash"), secret=True)
    cfg["channel"] = ask("Name of your private channel", cfg.get("channel") or "Telegarr")
    cfg.setdefault("min_free_gb", 20)
    write_private(CONFIG, cfg)

    client = make_client(cfg)
    await client.connect()
    if not await client.is_user_authorized():
        print("Sign in with your phone number, including the country code.")
        await client.start()
    try:
        channel = await find_channel(client, cfg["channel"])
    finally:
        await client.disconnect()
    print(f'\nSetup complete. Found your channel "{channel.title}".')
