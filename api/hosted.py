"""The hosted demo: sign-in, a model key each browser brings, and a Google sign-in each browser makes.

Turned on with DOCINTEL_HOSTED=1 (the Fly deployment sets it). On a laptop none of this runs.

- **Sign-in.** One or more logins from DEMO_LOGINS ("name:password,name2:password2"). Every page and every API call
  needs one, except the sign-in page itself and the health check. Wrong passwords are throttled per address.
- **The session lives in one cookie,** encrypted and signed with a key derived from SESSION_SECRET (Fernet), HttpOnly,
  Secure and SameSite=Lax. It holds the login name, the model key the browser brought, and the Google tokens. The
  server keeps none of it on disk; a restart or a new SESSION_SECRET signs everyone out.
- **The model key** is put in ``llm``'s per-request context and used for that browser's calls only (and for background
  work that browser starts: reading its uploads, watching its Drive folder). It is never logged, written to the
  database or shown back, only its last four characters.
- **Google Drive** uses the web sign-in (``gdrive.web_sign_in_url``); tokens go into the same cookie. Read-only scope.

What is shared: the workspace. Everyone with a login sees the same documents, including what someone else's Drive
folder brought in. That is the point of a demo workspace; the sign-in page says so.
"""

from __future__ import annotations

import base64
import contextvars
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, quote

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from docintel import llm
from docintel.config import settings

COOKIE = "equi_session"
SESSION_HOURS = float(os.getenv("SESSION_HOURS", "72"))
OPEN_PATHS = {"/login", "/healthz", "/favicon.ico"}
MAX_FAILURES, FAILURE_WINDOW = 10, 600  # wrong passwords per address per ten minutes


def enabled() -> bool:
    return settings.hosted


def logins() -> dict[str, str]:
    out = {}
    for pair in os.getenv("DEMO_LOGINS", "").split(","):
        if ":" in pair:
            name, pw = pair.split(":", 1)
            if name.strip() and pw:
                out[name.strip()] = pw
    return out


def _fernet() -> Fernet:
    secret = os.getenv("SESSION_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("SESSION_SECRET must be set (32+ characters) when DOCINTEL_HOSTED=1")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"equi-session:" + secret.encode()).digest()))


# --------------------------------------------------------------------------- #
# The session
# --------------------------------------------------------------------------- #


@dataclass
class Session:
    user: str | None = None
    sid: str = ""
    signed_in_at: float = 0.0
    keys: dict[str, str] = field(default_factory=dict)  # provider -> key
    google: dict | None = None  # token, refresh_token, expiry
    oauth: dict | None = None  # state and PKCE verifier while a Google sign-in is in flight
    dirty: bool = False  # write the cookie back on this response
    cleared: bool = False  # delete the cookie on this response
    _creds: object | None = None

    @property
    def signed_in(self) -> bool:
        return bool(self.user) and time.time() - self.signed_in_at < SESSION_HOURS * 3600

    def save(self) -> None:
        self.dirty = True

    def to_cookie(self) -> str:
        body = {"u": self.user, "s": self.sid, "t": self.signed_in_at, "k": self.keys, "g": self.google, "o": self.oauth}
        return _fernet().encrypt(json.dumps(body, separators=(",", ":")).encode()).decode()

    @classmethod
    def from_cookie(cls, raw: str | None) -> "Session":
        if not raw:
            return cls()
        try:
            body = json.loads(_fernet().decrypt(raw.encode(), ttl=int(SESSION_HOURS * 3600)))
        except (InvalidToken, ValueError):
            return cls()
        return cls(user=body.get("u"), sid=body.get("s") or "", signed_in_at=body.get("t") or 0.0,
                   keys=body.get("k") or {}, google=body.get("g"), oauth=body.get("o"))

    def drive_credentials(self):
        if self.google and self._creds is None:
            from docintel.connectors import gdrive

            self._creds = gdrive.credentials_from(self.google)
        return self._creds


_current: contextvars.ContextVar[Session | None] = contextvars.ContextVar("equi_session", default=None)


def current() -> Session:
    s = _current.get()
    if s is None:
        raise HTTPException(401, "Not signed in")
    return s


def key_hint(key: str | None) -> str | None:
    return f"…{key[-4:]}" if key else None


# --------------------------------------------------------------------------- #
# Middleware: read the cookie, require sign-in, put the key and Drive credentials in context, write the cookie back
# --------------------------------------------------------------------------- #


class SessionMiddleware:
    def __init__(self, app) -> None:
        self.app = app
        _fernet()  # fail at start, not on the first request, when SESSION_SECRET is missing

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        jar = SimpleCookie()
        try:
            jar.load(headers.get(b"cookie", b"").decode("latin-1"))
        except Exception:
            pass
        sess = Session.from_cookie(jar[COOKIE].value if COOKIE in jar else None)
        path = scope.get("path", "/")
        if not sess.signed_in and path not in OPEN_PATHS:
            if path.startswith("/api/"):
                resp = JSONResponse({"detail": "Sign in first"}, status_code=401)
            else:
                resp = RedirectResponse("/login" + ("?next=" + quote(path) if path not in ("/", "") else ""), 303)
            return await resp(scope, receive, send)

        from docintel.connectors import gdrive

        t1 = _current.set(sess)
        t2 = llm.use_keys(sess.keys)
        t3 = gdrive.use_credentials(sess.drive_credentials() if sess.signed_in else None)

        async def send_with_cookie(message):
            if message["type"] == "http.response.start" and (sess.dirty or sess.cleared):
                creds = sess._creds
                if creds is not None and sess.google is not None:  # a refreshed token goes back into the cookie
                    sess.google = gdrive.to_saved(creds)
                value = "" if sess.cleared else sess.to_cookie()
                age = 0 if sess.cleared else int(SESSION_HOURS * 3600)
                secure = "; Secure" if settings.public_url.startswith("https") else ""
                cookie = f"{COOKIE}={value}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax{secure}"
                message.setdefault("headers", []).append((b"set-cookie", cookie.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_with_cookie)
        finally:
            gdrive.reset_credentials(t3)
            llm.reset_keys(t2)
            _current.reset(t1)


# --------------------------------------------------------------------------- #
# Pages and endpoints
# --------------------------------------------------------------------------- #

router = APIRouter()
_failures: dict[str, list[float]] = {}
_fail_lock = threading.Lock()


def _throttled(addr: str) -> bool:
    now = time.time()
    with _fail_lock:
        recent = [t for t in _failures.get(addr, []) if now - t < FAILURE_WINDOW]
        _failures[addr] = recent
        return len(recent) >= MAX_FAILURES


def _failed(addr: str) -> None:
    with _fail_lock:
        _failures.setdefault(addr, []).append(time.time())


def _addr(request: Request) -> str:
    return request.headers.get("fly-client-ip") or (request.client.host if request.client else "?")


def _safe_next(n: str | None) -> str:
    return n if n and n.startswith("/") and not n.startswith("//") else "/"


@router.get("/healthz")
def healthz():
    return {"ok": True}


@router.get("/login", response_class=HTMLResponse)
def login_page(next: str | None = None, error: str | None = None):
    return _page("Sign in", f"""
      <form method="post" action="/login" class="card">
        <h1>Document Intelligence</h1>
        <p class="sub">Fund documents read by models, checked by code, with every number traced to its page.</p>
        {f'<div class="err">{html.escape(error)}</div>' if error else ''}
        <input type="hidden" name="next" value="{html.escape(_safe_next(next))}">
        <label>Login<input name="user" autocomplete="username" autofocus required></label>
        <label>Password<input name="password" type="password" autocomplete="current-password" required></label>
        <button type="submit">Sign in</button>
        <p class="fine">A shared demo workspace, already loaded with 46 fund documents, the synthetic test set plus real
        public factsheets. Browsing needs nothing else. To ask questions or read new files, add your own model key
        after signing in; it stays in your browser's session only.</p>
      </form>""")


@router.post("/login")
async def login(request: Request):
    form = parse_qs((await request.body()).decode())
    user, pw = (form.get("user") or [""])[0].strip(), (form.get("password") or [""])[0]
    nxt = _safe_next((form.get("next") or ["/"])[0])
    addr = _addr(request)
    if _throttled(addr):
        return RedirectResponse("/login?error=" + quote("Too many attempts. Try again in a few minutes."), 303)
    want = logins().get(user)
    if not want or not hmac.compare_digest(want.encode(), pw.encode()):
        _failed(addr)
        return RedirectResponse("/login?error=" + quote("That login and password do not match.") + "&next=" + quote(nxt), 303)
    sess = current() if _current.get() else Session()
    sess.user, sess.sid, sess.signed_in_at = user, secrets.token_urlsafe(12), time.time()
    sess.save()
    resp = RedirectResponse(nxt, 303)
    return resp


@router.post("/logout")
@router.get("/logout")
def logout():
    sess = current()
    _stop_watcher_of(sess)
    sess.cleared = True
    return RedirectResponse("/login", 303)


@router.get("/account", response_class=HTMLResponse)
def account_page(msg: str | None = None, error: str | None = None):
    sess = current()
    key = sess.keys.get(llm.provider_of(settings.models.extract))
    server = llm.key_source() == "server" and not key
    from docintel.connectors import gdrive

    drive = sess.google is not None
    can_drive = gdrive.web_client_config() is not None
    return _page("Account", f"""
      <div class="card">
        <a class="back" href="/#/">← Back to the app</a>
        <h1>Account</h1>
        <p class="sub">Signed in as <b>{html.escape(sess.user or '')}</b>. <a href="/logout">Sign out</a></p>
        {f'<div class="ok">{html.escape(msg)}</div>' if msg else ''}
        {f'<div class="err">{html.escape(error)}</div>' if error else ''}
        <h2>Model key</h2>
        <p>{'Your key ending <b>' + html.escape(key_hint(key) or '') + '</b> is in use for this browser.' if key else
            ('The workspace key is in use. You can use your own instead.' if server else
             'No key yet. Browsing works; Ask, re-reading a document and reading new files need one.')}</p>
        <form method="post" action="/account/key">
          <label>Anthropic API key<input name="key" type="password" autocomplete="off" placeholder="sk-ant-…" {'' if key else 'required'}></label>
          <div class="row"><button type="submit">{'Replace key' if key else 'Use this key'}</button>
          {'<button type="submit" name="remove" value="1" class="ghost">Remove key</button>' if key else ''}</div>
        </form>
        <p class="fine">The key is checked with one free call, then kept only inside this browser's encrypted session
        cookie. The server never writes it to disk, to the database or to a log, and forgets it when you sign out.
        Calls made with it are billed to your account; a full read of one document costs a few cents.</p>
        <h2>Google Drive</h2>
        <p>{'Connected, read-only. Choose the folder to watch on the <a href="/#/connect">Connect</a> page.' if drive else
            'Not connected. Connect to point the app at a folder of your own; access is read-only.' if can_drive else
            'Google sign-in is not configured on this deployment.'}</p>
        {'<form method="post" action="/api/connect/disconnect?back=1"><button class="ghost">Disconnect Drive</button></form>' if drive else
         '<form method="get" action="/api/connect/oauth/start"><button>Connect Google Drive</button></form>' if can_drive else ''}
      </div>""")


@router.post("/account/key")
async def set_key(request: Request):
    sess = current()
    form = parse_qs((await request.body()).decode())
    provider = llm.provider_of(settings.models.extract)
    if (form.get("remove") or [""])[0]:
        sess.keys.pop(provider, None)
        sess.save()
        return RedirectResponse("/account?msg=" + quote("Key removed."), 303)
    key = (form.get("key") or [""])[0].strip()
    if not key or len(key) > 512:
        return RedirectResponse("/account?error=" + quote("Paste a key first."), 303)
    try:
        llm.check_key(provider, key)
    except Exception as e:
        status = getattr(e, "status_code", None)
        why = "it was not accepted" if status in (401, 403) else f"the check failed ({type(e).__name__})"
        return RedirectResponse("/account?error=" + quote(f"That key could not be used: {why}."), 303)
    sess.keys[provider] = key
    sess.save()
    return RedirectResponse("/account?msg=" + quote(f"Key ending {key_hint(key)} is in use for this browser."), 303)


@router.get("/api/session")
def session_info():
    sess = current()
    key = sess.keys.get(llm.provider_of(settings.models.extract))
    return {"hosted": True, "user": sess.user, "key": "session" if key else llm.key_source(), "key_hint": key_hint(key),
            "drive": sess.google is not None}


# --------------------------------------------------------------------------- #
# Google sign-in (web flow)
# --------------------------------------------------------------------------- #


@router.post("/api/connect/oauth")
def oauth_start_json():
    """The Connect page's button: where to send the browser."""
    return {"auth_url": "/api/connect/oauth/start"}


@router.get("/api/connect/oauth/start")
def oauth_start():
    from docintel.connectors import gdrive

    sess = current()
    try:
        url, state, verifier = gdrive.web_sign_in_url()
    except FileNotFoundError as e:
        raise HTTPException(501, str(e))
    sess.oauth = {"state": state, "verifier": verifier}
    sess.save()
    return RedirectResponse(url, 303)


@router.get("/api/connect/oauth/callback")
def oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    from docintel.connectors import gdrive

    sess = current()
    pending, sess.oauth = sess.oauth or {}, None
    sess.save()
    if error or not code:
        return RedirectResponse("/account?error=" + quote(f"Google sign-in was not completed ({error or 'no code'})."), 303)
    if not state or not hmac.compare_digest(state, pending.get("state") or ""):
        return RedirectResponse("/account?error=" + quote("Google sign-in expired or came from another tab. Try again."), 303)
    try:
        creds = gdrive.web_finish(code, state, pending.get("verifier"))
    except Exception as e:
        return RedirectResponse("/account?error=" + quote(f"Google sign-in failed: {type(e).__name__}."), 303)
    sess.google, sess._creds = gdrive.to_saved(creds), None
    return RedirectResponse("/#/connect", 303)


def disconnect_drive() -> None:
    sess = current()
    _stop_watcher_of(sess)
    sess.google, sess._creds = None, None
    sess.save()


# --------------------------------------------------------------------------- #
# The watcher: one at a time, started by (and running as) the browser that chose the folder
# --------------------------------------------------------------------------- #

_watcher_owner: str | None = None
_stopper = None  # set by the server: a function that stops the watcher and forgets the folder


def watcher_owner() -> str | None:
    return _watcher_owner


def claim_watcher(stop_thread, stop_all) -> None:
    """This browser chose a folder: stop whoever's watcher was running, and remember how to stop this one."""
    global _watcher_owner, _stopper
    sess = current()
    stop_thread()
    _watcher_owner, _stopper = sess.sid, stop_all


def _stop_watcher_of(sess: Session) -> None:
    global _watcher_owner
    if _watcher_owner and _watcher_owner == sess.sid and _stopper:
        _stopper()
        _watcher_owner = None


# --------------------------------------------------------------------------- #
# The two server-rendered pages share one small stylesheet (the app's colours)
# --------------------------------------------------------------------------- #


def _page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)} · Document Intelligence</title>
<style>
  *{{box-sizing:border-box}} body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
  background:#194e3b;font:14px/1.55 -apple-system,BlinkMacSystemFont,"Inter","Segoe UI",sans-serif;color:#1f2a24}}
  .card{{width:min(460px,92vw);background:#fbfaf6;border-radius:18px;padding:34px 34px 26px;box-shadow:0 30px 80px rgba(0,0,0,.35)}}
  h1{{font-weight:300;font-size:30px;margin:0 0 6px;color:#194e3b;letter-spacing:-.01em}}
  h2{{font-size:12px;text-transform:uppercase;letter-spacing:.12em;color:#7a8580;margin:26px 0 6px}}
  .sub{{color:#5d6863;margin:0 0 20px}} label{{display:block;font-size:12.5px;color:#5d6863;margin:12px 0}}
  input{{display:block;width:100%;margin-top:5px;padding:10px 12px;border:1px solid #d9d6cc;border-radius:10px;font:inherit;background:#fff}}
  input:focus{{outline:2px solid #c8e36b;border-color:#194e3b}}
  button{{margin-top:8px;padding:10px 18px;border:0;border-radius:10px;background:#194e3b;color:#fff;font:inherit;font-weight:600;cursor:pointer}}
  button.ghost{{background:transparent;color:#194e3b;border:1px solid #d9d6cc}} .row{{display:flex;gap:8px}}
  .fine{{font-size:12px;color:#7a8580;margin-top:18px}} a{{color:#194e3b}} .back{{font-size:12.5px;text-decoration:none}}
  .err{{background:#f8e3e0;color:#a3352c;border-radius:10px;padding:9px 12px;margin:10px 0}}
  .ok{{background:#e8f2dc;color:#2f6b3d;border-radius:10px;padding:9px 12px;margin:10px 0}}
</style></head><body>{body}</body></html>""")
