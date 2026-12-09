# Contributing

1. Create a branch from `main`.
2. Install development dependencies: `make install` (or `python -m pip install -r requirements-dev.txt`).
3. Install the git hooks once: `python -m pip install pre-commit && pre-commit install`.
4. Make your change and add tests - behaviour changes without a test will not be merged.
5. Run `make check` (ruff + pytest with coverage; CI requires at least 90% coverage).
6. Update `CHANGELOG.md` for anything user-visible and open a pull request using the template.

Commit messages: short imperative subject line ("Reject MFA re-enrolment while enabled"), details in the body.

Never commit `.env`, database files, coverage output, or generated recovery codes. Report vulnerabilities
privately as described in [SECURITY.md](SECURITY.md).
