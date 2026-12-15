# The hosted demo (Fly.io)

A reviewer gets one link and one login. The workspace is already loaded (46 documents: the synthetic test set, the
manager letters and the real public factsheets), so every page works with no key. A reviewer can then bring their
own model key and their own Google Drive folder.

![sign in](img/hosted/1-login.png)

## What is per browser, and what is shared

| | Where it lives | Who sees it |
|---|---|---|
| Sign-in | encrypted, signed cookie (Fernet, key from `SESSION_SECRET`), HttpOnly, Secure, SameSite=Lax, 72 h | that browser |
| Model key | inside that cookie only; put in `llm.py`'s per-request context, and copied into background work that request starts | that browser; shown back only as its last 4 characters |
| Google sign-in | web OAuth (PKCE, state checked), tokens inside that cookie; read-only Drive scope | that browser |
| Drive watcher | one at a time, running as the browser that chose the folder; stops when it signs out or disconnects | everyone sees what it reads |
| Documents, values, review decisions | SQLite on the Fly volume | everyone with a login |

The key is never written to disk, the database, a trace or a log. With no key in the session the app falls back to
the configured provider's environment variable only if that secret is set on the app; otherwise Ask says to add one under Account.

![account](img/hosted/3-account.png)

## Deploy

```bash
brew install flyctl && fly auth login
python -m deploy.make_seed                     # deploy/seed/ from data/docintel.db (not committed)
fly apps create equi-docintel
fly volumes create equi_data --region ord --size 1 -a equi-docintel
fly secrets set -a equi-docintel \
  SESSION_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" \
  DEMO_LOGINS="equi:$(python3 -c 'import secrets;print(secrets.token_urlsafe(12))')" \
  GOOGLE_OAUTH_CLIENT_JSON="$(cat google-web-client.json)"
fly deploy --ha=false
fly secrets list -a equi-docintel               # values are not shown; keep the login you set somewhere safe
```

Google: the OAuth client must be a **Web application** client with the redirect URI
`https://equi-docintel.fly.dev/api/connect/oauth/callback`. While the consent screen is in testing mode, only the
Google accounts listed as test users can connect Drive.

## Run it

- Put the seed back (drops everything reviewers changed): `fly ssh console -a equi-docintel -C "python -m deploy.boot --reset"`, then `fly apps restart equi-docintel`.
- Change the login: `fly secrets set DEMO_LOGINS="name:password"` (restarts the app).
- Sign everyone out: set a new `SESSION_SECRET`.
- One machine only: SQLite, the live feed and the watcher are in one process.

## Try it locally

```bash
python -m deploy.make_seed
DOCINTEL_DATA_DIR=/tmp/vol DOCINTEL_HOSTED=1 SESSION_SECRET=$(python3 -c 'import secrets;print(secrets.token_urlsafe(40))') \
  DEMO_LOGINS=equi:demo PUBLIC_URL=http://localhost:8080 sh -c 'python -m deploy.boot && uvicorn api.server:app --port 8080'
```
