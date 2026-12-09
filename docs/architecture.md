# Architecture and design notes

## Transfer flow

```mermaid
sequenceDiagram
    participant U as Customer
    participant V as customer.transfer view
    participant L as ledger.transfer()
    participant D as SQLite
    U->>V: POST amount + wallet + one-time form key (CSRF checked)
    V->>L: parse cents, call transfer()
    L->>D: BEGIN IMMEDIATE
    L->>D: INSERT idempotency key (UNIQUE) - rejects double submit
    L->>D: UPDATE sender SET balance = balance - x WHERE balance >= x
    Note over L,D: rowcount 0 means insufficient funds, so rollback
    L->>D: UPDATE receiver SET balance = balance + x
    L->>D: INSERT transaction + INSERT block (prev_hash, hash)
    L->>D: COMMIT
```

Why it is safe:

- `BEGIN IMMEDIATE` takes SQLite's write lock up front, so two transfers cannot interleave.
- The debit is a single conditional `UPDATE ... WHERE balance_cents >= ?`, so there is no read-then-write race and
  the balance can never go negative (a `CHECK` constraint is the backstop).
- The wallet updates, the transaction row and the ledger block commit together or not at all.
- A unique idempotency key per form render makes a double-clicked or replayed submission a no-op.

## Ledger verification

`verify_chain()` walks every block in order and checks that:

1. `prev_hash` equals the previous block's hash (the genesis block uses 64 zeros);
2. the stored hash equals `SHA-256(prev_hash | data | timestamp)`;
3. the block's JSON payload equals the matching row in `transactions`;
4. every transaction has a block;
5. total wallet balances equal total completed deposits (money was only ever created by approved deposits).

SQLite triggers additionally refuse `UPDATE`/`DELETE` on `transactions` and `blocks`, so tampering needs the
triggers dropped first, which the verification then still catches unless the attacker recomputes the whole chain.

## Threat model summary

| Threat | Mitigation |
| --- | --- |
| Overdraft / double spend | conditional UPDATE, `BEGIN IMMEDIATE`, idempotency keys, `CHECK` constraint |
| Editing history | immutable triggers, hash chain, reconciliation of balances |
| CSRF / XSS | per-session CSRF token, auto-escaped templates, strict CSP with no inline script |
| Credential guessing | scrypt hashing, per-(client, username) throttle, address-wide throttle against password spraying, per-account lockout, generic errors, dummy hashing |
| Stolen or abandoned session | 30-minute sliding idle timeout, `HttpOnly`/`SameSite` cookie, password-version fingerprint |
| MFA bypass / replay | encrypted TOTP secret, one-time time-step (replay protection), one-time recovery codes, enrolment refused while MFA is on |
| Stolen session after password change | password-version fingerprint signs out other sessions |
| Privilege escalation | server-side role decorators on every route, user re-read from the database per request |
| Spreadsheet formula injection | CSV cells starting with `= + - @` are neutralised |

## Known limits (deliberate)

- Tamper-*evident*, not tamper-proof: anyone with full database write access can rebuild the entire chain. Real
  systems anchor hashes externally or use consensus.
- SQLite plus an in-process throttle means one instance only; see [deployment.md](deployment.md) for the PostgreSQL path.
