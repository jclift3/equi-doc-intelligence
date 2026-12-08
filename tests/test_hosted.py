"""The hosted demo (api/hosted.py): sign-in, a model key per browser that never leaves its session, Google sign-in
per browser, and the seed workspace. No model and no Google call is made."""

import contextvars
import sqlite3
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from docintel import llm
from docintel.config import settings

KEY = "sk-ant-test-0123456789abcdefWXYZ"


@pytest.fixture()
def hosted(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)  # a developer .env key would make the session report "server"
    monkeypatch.setenv("SESSION_SECRET", "x" * 40)
    monkeypatch.setenv("DEMO_LOGINS", "equi:open-sesame,jacob:pw2")
    object.__setattr__(settings, "hosted", True)
    from api import hosted as h

    h._failures.clear()
    monkeypatch.setattr(llm, "check_key", lambda provider, key: None)
    app = FastAPI()
    app.add_middleware(h.SessionMiddleware)
    app.include_router(h.router)

    @app.get("/api/probe")
    def probe():  # what a request handler sees: the key in context, and what a thread it starts sees
        seen = {}
        t = threading.Thread(target=contextvars.copy_context().run, args=(lambda: seen.update(k=llm.session_key("anthropic")),))
        t.start()
        t.join()
        return {"key": llm.session_key("anthropic"), "thread_key": seen["k"], "has_key": llm.has_key()}

    @app.get("/")
    def home():
        return {"home": True}

    yield TestClient(app, follow_redirects=False)
    object.__setattr__(settings, "hosted", False)


def sign_in(c, user="equi", pw="open-sesame"):
    return c.post("/login", data={"user": user, "password": pw, "next": "/"})


def test_everything_needs_sign_in(hosted):
    assert hosted.get("/api/probe").status_code == 401
    r = hosted.get("/")
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert hosted.get("/login").status_code == 200
    assert hosted.get("/healthz").json() == {"ok": True}


def test_wrong_password_is_refused_and_throttled(hosted):
    r = sign_in(hosted, pw="nope")
    assert "error=" in r.headers["location"] and "set-cookie" not in r.headers
    for _ in range(12):
        sign_in(hosted, pw="nope")
    r = sign_in(hosted)  # right password, but this address has failed too often
    assert "Too+many" in r.headers["location"] or "Too%20many" in r.headers["location"]


def test_sign_in_then_browse(hosted):
    r = sign_in(hosted)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert hosted.get("/").json() == {"home": True}
    s = hosted.get("/api/session").json()
    assert s["user"] == "equi" and s["key"] is None


def test_open_redirect_is_not_followed(hosted):
    r = hosted.post("/login", data={"user": "equi", "password": "open-sesame", "next": "//evil.example"})
    assert r.headers["location"] == "/"


def test_a_brought_key_stays_in_the_session_and_reaches_background_work(hosted):
    sign_in(hosted)
    r = hosted.post("/account/key", data={"key": KEY})
    assert r.status_code == 303 and "WXYZ" in r.headers["location"]
    raw = hosted.cookies.get("equi_session")
    assert KEY not in raw and "sk-ant" not in raw  # encrypted, not just encoded
    probe = hosted.get("/api/probe").json()
    assert probe == {"key": KEY, "thread_key": KEY, "has_key": True}
    s = hosted.get("/api/session").json()
    assert s["key"] == "session" and s["key_hint"] == "…WXYZ" and KEY not in str(s)
    assert KEY not in hosted.get("/account").text
    # another browser signed in with the same login does not get it
    other = TestClient(hosted.app, follow_redirects=False)
    sign_in(other)
    assert other.get("/api/probe").json()["key"] is None
    # and it is gone after removing it, and after signing out
    hosted.post("/account/key", data={"remove": "1"})
    assert hosted.get("/api/probe").json()["key"] is None
    hosted.post("/account/key", data={"key": KEY})
    hosted.get("/logout")
    assert hosted.get("/api/probe").status_code == 401


def test_a_key_that_fails_the_check_is_not_kept(hosted, monkeypatch):
    class Bad(Exception):
        status_code = 401

    def refuse(provider, key):
        raise Bad("invalid x-api-key")

    monkeypatch.setattr(llm, "check_key", refuse)
    sign_in(hosted)
    r = hosted.post("/account/key", data={"key": KEY})
    assert "error=" in r.headers["location"]
    assert hosted.get("/api/probe").json()["key"] is None


def test_a_tampered_cookie_is_not_a_session(hosted):
    sign_in(hosted)
    raw = hosted.cookies.get("equi_session")
    hosted.cookies.clear()
    hosted.cookies.set("equi_session", raw[:-6] + "AAAAAA")
    assert hosted.get("/api/probe").status_code == 401


def test_hosted_without_any_key_says_where_to_add_one(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    object.__setattr__(settings, "hosted", True)
    try:
        with pytest.raises(llm.LLMError, match="Account"):
            llm.get_client("claude-sonnet-5-5")
        t = llm.use_keys({"anthropic": KEY})
        try:
            assert llm.key_source() == "session"
            a = llm.get_client("claude-sonnet-5-5")
            assert a is llm.get_client("claude-sonnet-5-5")  # one client per key, reused
            assert a._client.api_key == KEY
        finally:
            llm.reset_keys(t)
    finally:
        object.__setattr__(settings, "hosted", False)


def test_hosted_never_falls_back_to_the_servers_drive_token(tmp_path, monkeypatch):
    from docintel.connectors import gdrive

    token = settings.google_token_path
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text('{"token": "t", "refresh_token": "r", "client_id": "c", "client_secret": "s"}')
    object.__setattr__(settings, "hosted", True)
    try:
        assert gdrive.load_credentials() is None
    finally:
        object.__setattr__(settings, "hosted", False)
        token.unlink()


def test_google_sign_in_checks_its_state(hosted, monkeypatch):
    from docintel.connectors import gdrive

    monkeypatch.setattr(gdrive, "web_sign_in_url", lambda: ("https://accounts.google.com/o/oauth2/auth?x=1", "st4te", "v"))
    called = {}

    class Creds:
        token, refresh_token, expiry = "tok", "ref", None

    monkeypatch.setattr(gdrive, "web_finish", lambda code, state, verifier: called.update(v=verifier) or Creds())
    sign_in(hosted)
    r = hosted.get("/api/connect/oauth/start")
    assert r.headers["location"].startswith("https://accounts.google.com/")
    bad = hosted.get("/api/connect/oauth/callback", params={"code": "c", "state": "other"})
    assert "error=" in bad.headers["location"] and not called
    hosted.get("/api/connect/oauth/start")
    ok = hosted.get("/api/connect/oauth/callback", params={"code": "c", "state": "st4te"})
    assert ok.headers["location"] == "/#/connect" and called["v"] == "v"
    assert hosted.get("/api/session").json()["drive"] is True
    assert "tok" not in hosted.cookies.get("equi_session")


def test_seed_lands_on_the_volume_with_paths_rewritten(tmp_path, monkeypatch):
    from deploy import boot

    seed = tmp_path / "seed"
    (seed / "files").mkdir(parents=True)
    (seed / "files" / "abc_doc.pdf").write_bytes(b"%PDF")
    con = sqlite3.connect(seed / "docintel.db")
    con.execute("CREATE TABLE documents (id INTEGER PRIMARY KEY, raw_bytes_path TEXT)")
    con.execute("CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO documents VALUES (1, '/Users/someone/code/x/data/files/abc_doc.pdf')")
    con.execute("INSERT INTO sync_state VALUES ('drive_folder_id', 'folder'), ('seen:local:a', '1')")
    con.commit()
    con.close()
    data = tmp_path / "volume"
    monkeypatch.setattr(boot, "SEED", seed)
    monkeypatch.setattr(boot, "DATA", data)
    monkeypatch.setattr(boot, "DB", data / "docintel.db")
    assert "seeded" in boot.seed()
    assert "already" in boot.seed()  # a restart keeps what reviewers did
    con = sqlite3.connect(data / "docintel.db")
    assert con.execute("SELECT raw_bytes_path FROM documents").fetchone()[0] == str(data / "files" / "abc_doc.pdf")
    assert [r[0] for r in con.execute("SELECT key FROM sync_state")] == ["seen:local:a"]
    assert (data / "files" / "abc_doc.pdf").exists()
