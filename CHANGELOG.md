# Changelog

## 2.4.0

### Fixed
- **MFA login crashed (HTTP 500) after a `SECRET_KEY` rotation.** The undecryptable secret was passed to the TOTP
  library as base32. Login now fails like any wrong code and the user can be re-enrolled, as documented.
- **Non-ASCII authenticator codes caused a 500** (`secrets.compare_digest` on `str`); codes are now compared as bytes.
- **MFA could be re-enrolled while already enabled.** A session that had opened the setup page earlier kept a pending
  secret in its cookie and could replace the active secret without proving the current factor. Enrolment is now
  refused when MFA is on.
- **One-time credentials were burned on attempts that could not succeed:** a recovery/TOTP code entered for a locked
  account, or together with a wrong current password on the change-password page. Credentials are now only consumed
  after the password check passes and the account is not locked.
- The audit log recorded IP address and user agent but never displayed them; both are now shown (user agent on hover).
- `run.bat` probed only Flask/dotenv (so it crashed on a missing `pyotp`/`cryptography`) and claimed Python 3.10 works.
- Unhandled server errors now render the friendly error page (no stack trace) instead of the bare default response.

### Added
- **Idle session timeout** (30 minutes, `CRYPTO_BANK_SESSION_MINUTES`), enforced server-side via signed-cookie age.
- **Address-wide login throttle** (`LOGIN_IP_MAX_ATTEMPTS`, default 25) to stop one client from spraying guesses across
  many usernames; complements the existing per-(client, username) throttle and per-account lockout.
- `Permissions-Policy` and `Cross-Origin-Opener-Policy` response headers.
- **Ledger tamper-detection tests:** an attacker who drops the immutability triggers and then edits, deletes, reorders
  or forges blocks/transactions is now proven to be caught by `verify_chain()` (previously only the triggers and the
  balance reconciliation were tested).
- Tests for the `unlock-user` CLI command, the idempotency key, config validation and the module entry point.
- Developer tooling: `Makefile`, `.editorconfig`, extra pre-commit hooks, issue/PR templates, documented `.env.example`.

### Changed
- CI split into test matrix, dependency audit and Docker jobs; the Docker job now smoke-tests `/healthz`, and
  superseded runs are cancelled.
- 186 tests, 97% coverage.

## 2.3.0

- Added a change-password page (`/security/password`). It requires the current password (plus an MFA code when MFA is
  on), is rate limited, and signs out every other session for the account.
- Added an administrator **Users** page with an unlock button for temporarily locked accounts; unlocks are audited.
- Added `CRYPTO_BANK_DEMO=1` demo mode that seeds fake data into an empty database and shows the demo logins on the
  login page, plus a `render.yaml` Blueprint and `$PORT` support in the Dockerfile for one-click public demos.
- Moved demo seeding into `cryptobank/demo.py` so the script and the app share one implementation.
- Repository hygiene: ignore `*.log` and coverage output; README restructured with architecture diagrams and a
  design-notes document (`docs/architecture.md`).
- 162 tests, 95% coverage.

## 2.2.0

- Added one-time transfer form keys, a three-request pending-deposit cap, and atomic employee creation plus audit logging.
- Increased recovery-code entropy to 64 bits and switched new recovery-code verification to keyed HMAC.
- Added setuptools package data so installed distributions include Flask templates and static assets.
- Added regression coverage for duplicate transfer submissions and deposit-request limits.

## 2.1.0

- Added encrypted TOTP MFA with replay protection and one-time recovery codes.
- Added immutable SQLite triggers for transaction and block records plus wallet/deposit reconciliation during verification.
- Added concurrent-transfer, MFA recovery, replay, and ledger-tampering regression coverage.
- Added additive SQLite schema migrations for the 2.0 schema; existing 2.0 databases no longer need deletion.
- Added a release workflow gate for lint and tests, CI dependency auditing, coverage artifacts, Docker builds, and a health endpoint.

## 2.0.0

### Security fixes
- **Fixed:** any logged-in customer could open `/blocks` and read every transaction. The ledger is now employee-only.
- **Fixed:** the base template had no `.html` name, so Flask auto-escaping was off for it. All templates now live in
  `templates/*.html` and are auto-escaped.
- **Fixed:** `from datetime import UTC` crashed on Python 3.10 although the README promised 3.10 support.
- **Fixed:** login showed different errors for a wrong role vs. wrong password. The role dropdown is gone (the role
  comes from the account) and the error is generic.
- **Fixed:** non-ASCII CSRF tokens raised a 500 in `secrets.compare_digest`.
- Added login throttling, a mandatory `SECRET_KEY` outside debug/test, security headers with a strict CSP,
  case-insensitive unique usernames, password length limits and CSV formula-injection protection.
- Dependencies upgraded (Flask >= 3.1.3); Dependabot enabled.

### Correctness
- Money is stored as integer cents (previously floating point).
- All balance changes run in explicit database transactions (`db.transaction`), with business logic in `ledger.py`.
- `verify_chain()` detects tampering with blocks or transactions; shown in the UI and via CLI.

### Structure and tooling
- Split the 1,100-line single file into an application factory, blueprints, templates and static files.
- Removed dead "tab session" code and the per-request `init_db()` call.
- Added pagination, audit log page, `seed_demo.py`, Flask CLI commands, Dockerfile, GitHub Actions CI,
  pytest suite, ruff config, LICENSE and screenshots.

### Upgrade note
Databases from versions before 2.0 are not supported; back them up and re-create them. Version 2.0 databases migrate
additively at startup; demo data can be regenerated with `python seed_demo.py`.
