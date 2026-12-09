# Security Policy

CryptoBank is an educational project and must not be used for real funds or personal financial data.

## Reporting a vulnerability

Please do **not** open a public issue for a suspected vulnerability.

- Preferred: use GitHub's private reporting - **Security -> Report a vulnerability** on the repository page.
- Otherwise contact the repository owner privately.

Include a concise description, reproduction steps and the affected version. Do not include secrets, credentials or
personal data. Expect an acknowledgement within a few days; this is a hobby/education project, so there is no SLA.

## Scope

In scope: authentication, session handling, CSRF/CSP, access control between customer / employee / admin roles,
money movement and ledger integrity.
Out of scope: the documented limitations in the README (single-instance SQLite, in-process throttling, no e-mail
delivery) and anything requiring direct write access to the host or database file.

## Supported versions

Security fixes are made on the latest `main` branch only.
