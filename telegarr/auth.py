"""The web UI username, password and sign-ins."""
import hashlib
import hmac
import json
import re
import secrets
import time

from .config import DATA, write_private

SESSIONS = DATA / "sessions.json"
MIN_LENGTH = 10
USERNAME = "admin"                         # until a person picks another one
SESSION_DAYS = 30
MAX_FAILURES, WINDOW = 10, 900             # wrong tries per address, and in how many seconds


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}${key.hex()}"


def check_password(password, stored):
    salt, _, _ = stored.partition("$")
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), stored)


def valid_username(name):
    return bool(re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", name))


def same_username(name, cfg):
    """Capitals don't matter: phones like to add one."""
    return hmac.compare_digest(name.strip().lower().encode(), cfg.get("web_username", USERNAME).lower().encode())


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Sessions:
    """Signed-in browsers. Only a hash of each token is kept on disk."""

    def __init__(self):
        try:
            self.d = json.loads(SESSIONS.read_text())
        except (OSError, ValueError):
            self.d = {}
        self.failures = {}

    def save(self):
        now = time.time()
        self.d = {k: v for k, v in self.d.items() if v > now}
        write_private(SESSIONS, self.d)

    def create(self):
        token = secrets.token_urlsafe(32)
        self.d[digest(token)] = time.time() + SESSION_DAYS * 86400
        self.save()
        return token

    def valid(self, token):
        return bool(token) and self.d.get(digest(token), 0) > time.time()

    def end(self, token):
        if self.d.pop(digest(token or ""), None):
            self.save()

    def blocked(self, address):
        recent = [t for t in self.failures.get(address, []) if t > time.time() - WINDOW]
        self.failures[address] = recent
        return len(recent) >= MAX_FAILURES

    def failed(self, address):
        self.failures.setdefault(address, []).append(time.time())


def forget_sessions():
    SESSIONS.unlink(missing_ok=True)
