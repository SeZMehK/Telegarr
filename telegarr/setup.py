"""Interactive setup: asks for settings, checks them, and signs in to Telegram."""
import getpass
import os

from telethon import utils

from .arr import Arr, app_sees_folder, check_app, is_library
from .auth import MIN_LENGTH, USERNAME, forget_sessions, hash_password, valid_username
from .config import CONFIG, app_list, load_config, set_apps, write_private
from .storage import prepare_folder
from .telegram import NotReady, find_channel, make_client


def ask(prompt, old=None, secret=False, optional=False):
    hint = f" [{'keep current' if secret else old}]" if old else ""
    while True:
        v = (getpass.getpass if secret else input)(f"{prompt}{hint}: ").strip() or old
        if v or optional:
            return v or ""


def yes(prompt, default):
    v = input(f"{prompt} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return v.startswith("y") if v else default


def ask_folder(prompt, old):
    while True:
        path = ask(prompt, old).rstrip("/")
        problem = prepare_folder(path)
        if not problem:
            print("  OK: writable")
            return path
        print(f"  Problem: {problem}")


def ask_app(cfg, kind, what):
    apps = app_list(cfg)
    old = next((a for a in apps if a["kind"] == kind), None)
    name = old["name"] if old else kind.capitalize()
    print(f"\n--- {name} ({what}) ---")
    if not yes(f"Use {name}?", True):
        set_apps(cfg, [a for a in apps if a is not old])
        return
    new = {"id": kind, "name": name, "kind": kind, **(old or {})}
    while True:
        url = ask(f"{name} address, like http://192.0.2.10:{7878 if kind == 'radarr' else 8989}", new.get("url"))
        if "://" not in url:
            url = "http://" + url
        key = ask(f"{name} API key, from Settings > General (hidden as you type)", new.get("key"), secret=True)
        app = Arr(name, url, key, kind=kind)
        try:
            print(f"  OK: {name} {check_app(app)}")
            break
        except ValueError as e:
            print(f"  {e}")
    print(f"Use a folder just for Telegarr, not one of your {name} library folders.")
    while True:
        local = ask_folder(f"Download folder for {what}", new.get("local_dir"))
        seen = ask(f"The same folder as {name} sees it", new.get("app_dir") or local).rstrip("/")
        if not is_library(Arr(name, app.url, key, local, seen, kind)):
            break
        print(f"  Problem: that is one of {name}'s library folders. Choose another one.")
    new.update(url=app.url, key=key, local_dir=local, app_dir=seen)
    set_apps(cfg, [new if a is old else a for a in apps] if old else [*apps, new])
    sees = app_sees_folder(Arr(name, app.url, key, local, seen, kind))
    if sees:
        print(f"  OK: {name} sees it too")
    elif sees is None:
        print(f"  Couldn't check whether {name} sees that folder.")
    else:
        print(f"  Warning: {name} doesn't see {seen}. Imports will fail until it does.")


def ask_sign_in(cfg):
    while True:
        name = ask("Username", cfg.get("web_username") or USERNAME)
        if valid_username(name):
            break
        print("  Use up to 64 letters, numbers and . _ - @, without spaces.")
    keep = ", or Enter to keep the current one" if cfg.get("web_password") else ""
    while True:
        one = getpass.getpass(f"Password, at least {MIN_LENGTH} characters{keep} (hidden as you type): ")
        if not one and keep:
            break
        if len(one) < MIN_LENGTH:
            print("  That's too short.")
        elif getpass.getpass("The same password again: ") != one:
            print("  They don't match. Try again.")
        else:
            cfg["web_password"] = hash_password(one)
            break
    cfg["web_username"] = name
    forget_sessions()                        # sign out every browser


async def password():
    os.umask(0o007)
    cfg = load_config()
    print("Choose a username and password for the Telegarr web UI. Don't reuse your Telegram password.")
    ask_sign_in(cfg)
    write_private(CONFIG, cfg)


async def setup():
    os.umask(0o007)
    cfg = load_config()
    ask_app(cfg, "radarr", "movies")
    ask_app(cfg, "sonarr", "TV episodes")
    if len(app_list(cfg)) > 2:
        print("\nYour other Radarrs and Sonarrs stay as they are. Change them in the web UI.")
    if not app_list(cfg):
        raise SystemExit("Telegarr needs at least one of Radarr or Sonarr.")

    print("\n--- Telegram ---")
    print("Get your own api_id and api_hash at https://my.telegram.org/apps. The steps are at")
    print("https://github.com/SeZMehK/Telegarr/blob/main/docs/INSTALL.md#get-your-api_id-and-api_hash")
    while True:
        api_id = str(ask("api_id", cfg.get("api_id")))
        if api_id.isdigit():
            break
        print("  That should be a number.")
    cfg["api_id"] = api_id
    cfg["api_hash"] = ask("api_hash (hidden as you type)", cfg.get("api_hash"), secret=True)
    cfg["channel"] = ask("Name of your private channel", cfg.get("channel") or "Telegarr")
    cfg.pop("channel_id", None)
    cfg.setdefault("min_free_gb", 20)

    if not cfg.get("web_password"):
        print("\n--- Web UI ---")
        print("It stays off until it has a password.")
        if yes("Turn it on?", True):
            ask_sign_in(cfg)
    write_private(CONFIG, cfg)

    client = make_client(cfg)
    await client.connect()
    if not await client.is_user_authorized():
        print("Sign in with your phone number, including the country code.")
        await client.start()
    try:
        channel = await find_channel(client, cfg["channel"])
        cfg["channel_id"] = utils.get_peer_id(channel)
        write_private(CONFIG, cfg)
    except NotReady as e:
        raise SystemExit(str(e)) from None
    finally:
        await client.disconnect()
    print(f'\nSetup complete. Found your channel "{channel.title}".')
