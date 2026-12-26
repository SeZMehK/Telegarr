"""A running web UI for the tests."""
import asyncio
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from telegarr import auth, web
from telegarr.auth import hash_password
from telegarr.logs import Logs

PASSWORD = "correct horse"
H = {"X-Telegarr": "1"}


@pytest.fixture
def ui(world, monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "SESSIONS", tmp_path / "sessions.json")
    monkeypatch.setattr(web, "CONFIG", tmp_path / "config.json")
    world.tg.is_connected = lambda: True
    world.cfg = {"channel": "Films", "web_password": hash_password(PASSWORD), "min_free_gb": 0}
    for k, d in (("radarr", "movies"), ("sonarr", "tv")):       # settings as 0.5.0 left them
        world.cfg.update({f"{k}_url": getattr(world, k).url, f"{k}_key": "secret-key",
                          f"{k}_local_dir": str(tmp_path / d), f"{k}_app_dir": f"/app/{d}"})
    d = world.drop()

    def run(steps, sign_in=True):
        async def go():
            world.logs = Logs(world.cfg, tmp_path / "logs")
            async with TestClient(TestServer(web.make_app(d, world.cfg, world.logs))) as c:
                if sign_in:
                    assert (await c.post("/api/login", json={"username": "Admin", "password": PASSWORD}, headers=H)).status == 200
                await steps(c)
        asyncio.run(go())
    world.run, world.d = run, d
    return world


def NSLog():
    return Logs({}, Path("/nonexistent"))
