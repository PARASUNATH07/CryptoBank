# CryptoBank

[![CI](https://github.com/PARASUNATH07/CryptoBank/actions/workflows/ci.yml/badge.svg)](https://github.com/PARASUNATH07/CryptoBank/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)
![License](https://img.shields.io/badge/license-MIT-green)

A Flask + SQLite demo bank built around a **tamper-evident, hash-linked ledger**: role-based access
(customer / employee / admin), employee-approved deposits, atomic wallet transfers and an integrity check that
detects edited, deleted or reordered records.

**Highlights:** integer-cent money handling and atomic, double-spend-safe transfers - TOTP MFA with recovery codes -
CSRF, strict CSP, idle session timeout, layered login throttling and audit logging - 186 tests at 97% coverage,
including tests that tamper with the ledger and prove it is detected - CI on Python 3.11-3.14, Docker.

> Educational project. Despite the name it is not a real cryptocurrency platform or a production financial system.

**Live demo:** deploy your own in one click with the Render Blueprint (see [docs/deployment.md](docs/deployment.md#one-click-public-demo-render)); demo login: `demo_admin` / `demo-password-123`.

| Customer wallet | Ledger explorer with integrity check |
|---|---|
| ![Customer dashboard](docs/screenshots/customer-dashboard.png) | ![Ledger explorer](docs/screenshots/ledger-explorer.png) |
| **Employee deposit review** | **Admin report** |
| ![Employee requests](docs/screenshots/employee-requests.png) | ![Admin reports](docs/screenshots/admin-reports.png) |

## Features

- **Customers** register, request deposits, send funds to other wallets and browse paginated history.
- **Employees** approve or reject deposits, browse customers and all transactions, export CSV and inspect the ledger.
- **Administrators** additionally add staff, unlock locked accounts, view system reports and read an **audit log**
  of employee actions.
- **Account security:** change-password with automatic sign-out of other sessions, optional encrypted TOTP MFA with
  one-time recovery codes and replay protection, database-backed temporary account lockouts, per-(client, username)
  and address-wide login throttling, a 30-minute idle session timeout, session rotation on login, and an audit log
  that records the IP address and user agent of every employee action.
- **Ledger:** every transaction appends a block `hash = SHA-256(prev_hash | data | timestamp)`.
  `verify_chain()` recomputes all hashes and cross-checks every block against the transactions table, so edited,
  deleted or reordered records are detected (shown in the UI and via `flask --app cryptobank verify-chain`).

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

python seed_demo.py                # optional: fake users + transactions (demo_admin, alice, bob ... / demo-password-123)
python bootstrap_admin.py          # or create your own administrator instead
python run.py                      # http://127.0.0.1:5000
```

`run.py` creates a `.env` with a random secret key on first launch. Windows users can double-click `run.bat`.
After signing in, use **Security** in the navigation to enroll an authenticator app for MFA.
Shortcuts (`make install run seed test lint check`) are in the [Makefile](Makefile).

### Configuration

All settings are environment variables (or entries in `.env`; see [.env.example](.env.example)).

| Variable | Default | Purpose |
| --- | --- | --- |
| `CRYPTO_BANK_SECRET_KEY` | _required_ | Signs sessions; also derives the MFA-secret encryption key |
| `CRYPTO_BANK_DATABASE` | `database.db` | SQLite file path |
| `CRYPTO_BANK_COOKIE_SECURE` | `0` | `1` behind HTTPS: `Secure` cookie + HSTS |
| `CRYPTO_BANK_TRUSTED_PROXY_COUNT` | `0` | Number of trusted reverse proxies (client IP / scheme) |
| `CRYPTO_BANK_SESSION_MINUTES` | `30` | Idle timeout for signed-in sessions |
| `CRYPTO_BANK_MFA_ISSUER` | `CryptoBank` | Label shown in authenticator apps |
| `CRYPTO_BANK_DEMO` | `0` | `1` seeds fake data and shows the public demo logins (throw-away deployments only) |

### Docker

```bash
docker build -t cryptobank .
docker run -p 8000:8000 -v cryptobank-data:/data \
  -e CRYPTO_BANK_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')" cryptobank
```

Create the first admin with `docker exec -it <container> flask --app cryptobank create-admin`.

## Development

```bash
python -m pip install -r requirements-dev.txt
python -m pytest --cov             # 186 tests, currently 97% coverage
ruff check .                       # or simply: make check
```

CI runs lint and tests on Python 3.11 - 3.14, a dependency audit, and a Docker build with a `/healthz` smoke test
(`.github/workflows/ci.yml`).

The ledger tests (`tests/test_ledger.py`) simulate an attacker with raw database access: they drop the immutability
triggers, then edit, delete, reorder and forge records, and assert that `verify_chain()` reports the first bad block.

## How it works

```mermaid
flowchart LR
    B[Browser] -->|CSRF-protected form| R[Flask blueprints<br/>auth / customer / employee / admin]
    R -->|role decorators| L[ledger.py<br/>business rules]
    L -->|BEGIN IMMEDIATE| D[(SQLite)]
    D --- W[wallets<br/>integer cents]
    D --- T[transactions<br/>immutable]
    D --- K[blocks<br/>hash chain]
```

Each completed transaction appends a block whose hash covers the previous block, so any edit breaks every later link:

```mermaid
flowchart LR
    G["genesis<br/>0000..."] --> B1["Block 1<br/>hash = SHA-256(prev | data | ts)"]
    B1 --> B2["Block 2<br/>prev_hash = Block 1 hash"]
    B2 --> B3["Block 3<br/>prev_hash = Block 2 hash"]
```

More detail on the transfer flow, ledger verification and threat model is in [docs/architecture.md](docs/architecture.md).

## Project layout

```text
cryptobank/
├── __init__.py        # create_app() application factory
├── db.py              # schema, connection, transaction() context manager, create_user()
├── ledger.py          # transfer / deposit logic, block creation, verify_chain()
├── security.py        # CSRF, role decorators, login throttle, security headers
├── validation.py      # integer-cent money parsing/formatting, username/password rules
├── demo.py            # fake demo data (seed_demo.py and CRYPTO_BANK_DEMO=1)
├── cli.py             # flask init-db | create-admin | verify-chain | unlock-user
├── blueprints/        # auth, customer, employee, admin routes
├── templates/         # Jinja templates (auto-escaped)
└── static/            # CSS/JS, Bootstrap 5.3.2 vendored (MIT)
tests/                 # pytest suite
docs/                  # architecture notes, deployment guide, screenshots
.github/               # CI, release workflow, Dependabot, issue/PR templates
run.py  wsgi.py  seed_demo.py  bootstrap_admin.py  Makefile
```

## Design decisions

- **Integer cents, never floats.** Balances and amounts are `INTEGER` minor units; input is parsed with a strict
  regex (rejects `1e3`, `NaN`, `-5`, non-ASCII digits, more than two decimals). `CHECK (balance_cents >= 0)` is a
  database-level safety net.
- **Atomic money movement.** Each operation runs in one `BEGIN IMMEDIATE` transaction: a conditional
  `UPDATE ... WHERE balance_cents >= ?` prevents overdrafts and double-spends, and the transaction row and ledger block
  commit or roll back together. Approvals use `WHERE status = 'pending'` so a request can only be handled once.
- **Authorization on the server.** Role checks are decorators on every route; the user is re-read from the database on
  each request, so deleted accounts lose access immediately. A test matrix covers every page for every role.
- **Defence in depth.** CSRF tokens on every POST, password hashing (scrypt), session reset on login with a sliding
  idle timeout, generic login errors with constant-time dummy hashing, layered throttling (per client+username,
  per address, per account), `HttpOnly`/`SameSite` cookies, optional `Secure` cookie + HSTS, `no-store` caching for
  signed-in pages, and a strict Content-Security-Policy (no inline scripts or third-party assets - Bootstrap is
  vendored). One-time credentials (TOTP steps, recovery codes) are only consumed when an attempt could succeed.
  CSV export neutralises spreadsheet formula injection.
- **Tamper-resistant ledger.** Immutable SQLite triggers reject direct edits or deletes of transactions and blocks;
  verification also reconciles wallet balances against completed deposits.

## Limitations (deliberate scope)

- SQLite and an in-process login throttle suit a single-instance demo, not concurrent financial workloads. A real
  deployment needs PostgreSQL, a shared rate-limit store, migrations, HTTPS, monitoring, backups and a secret manager.
- Someone with full write access to the database could recompute every hash; real ledgers add consensus or external
  anchoring.
- No email verification or password-reset delivery yet (a signed-in user can change their password; a forgotten
  password needs an administrator or the CLI).
- MFA secrets are encrypted with a key derived from `SECRET_KEY`; rotating that key requires re-enrolling MFA.
- Recovery codes are keyed-HMAC values so verification remains fast; login throttling still limits repeated attempts.
- Account lockout is a deliberate abuse-resistance trade-off: attackers who know a username can temporarily deny access.
  The address-wide throttle can likewise block many users behind one shared NAT address.
- Sign-up has no CAPTCHA or rate limit. E-mail delivery (verification, password reset) needs a transactional provider;
  see `docs/deployment.md` for the production integration boundary.

## Roadmap

- PostgreSQL + SQLAlchemy/Alembic data layer (see `docs/deployment.md`)
- Shared rate-limit store (Redis) so more than one instance can run
- Password reset and e-mail verification through a transactional e-mail provider
- Periodic external anchoring of the latest block hash

## Third-party software

Bootstrap 5.3.2 (MIT) is bundled in `cryptobank/static/vendor/bootstrap/` together with its license.

## License

[MIT](LICENSE)
