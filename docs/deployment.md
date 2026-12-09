# Deployment notes

CryptoBank is ready for a single-instance Docker deployment with SQLite. Set a strong
`CRYPTO_BANK_SECRET_KEY`, use HTTPS, set `CRYPTO_BANK_COOKIE_SECURE=1`, and mount `/data` as persistent storage.

## One-click public demo (Render)

`render.yaml` is a Render Blueprint. Push the repository to GitHub, choose **New > Blueprint** in Render and select
the repo. It builds the Dockerfile, generates a random `CRYPTO_BANK_SECRET_KEY`, enables secure cookies and sets
`CRYPTO_BANK_DEMO=1`, which seeds fake users and transactions into an empty database and prints the demo logins on the
login page. The free tier has no persistent disk and sleeps when idle, so the data resets on restart - ideal for a
demo, wrong for anything real. `CRYPTO_BANK_TRUSTED_PROXY_COUNT=1` assumes exactly one proxy in front of the app
(Render's load balancer); verify that against your platform's documentation before copying it elsewhere. The same
Dockerfile works on Fly.io or Railway because it honours `$PORT`.

Never enable demo mode with real data: the demo passwords are public.

## Reverse proxies

Set `CRYPTO_BANK_TRUSTED_PROXY_COUNT` only to the exact number of trusted proxies in front of the application. This
enables Werkzeug `ProxyFix` for the client IP and HTTPS scheme used by audit logs and rate limiting. Do not enable it
when clients can connect directly, and never trust arbitrary `X-Forwarded-For` headers.

## PostgreSQL path

The current data layer deliberately uses SQLite-specific `BEGIN IMMEDIATE` semantics to demonstrate safe local
wallet transfers. Moving to PostgreSQL should be a dedicated migration: replace the database adapter with a
PostgreSQL/SQLAlchemy transaction layer, convert `?` parameters to the target driver's placeholders, and add
Alembic migrations. Do not point the current SQLite configuration at PostgreSQL directly.

## Email integration

Password-reset and verification emails need a transactional provider (for example Postmark, Resend, SES, or SMTP)
and a verified sender domain. Keep provider API keys in a secret manager, store only hashed reset tokens, and rate
limit reset requests. These services are intentionally not hard-coded into the demo.

## Release checklist

1. Run `python -m pytest -q` and `python -m ruff check .`.
2. Set production secrets outside source control.
3. Build and scan the Docker image.
4. Back up the database and verify `flask --app cryptobank verify-chain`.
5. Tag the release and publish the generated source archive from GitHub Actions.
