# P47 Method — data contracts & schema-change guard (run-book)

SAMPLE business: Hazara Distribution Co, Abbottabad (fictional).
The rules below are the deliverable; the numbers prove they work.

## The rules

1. **No file loads on trust.** Every drop is judged against the
   contract version in force on its date, before loading. The
   verdict is recorded either way (`drop_audit`), so "did it load?"
   is never a guess.
2. **The contract is the promise, in code.** One JSON file per
   source per version (`contracts/`): columns, types, nullability
   and null-rate caps, enum values, key columns, freshness,
   volume bounds, value/median bounds, cross-column rules, owning
   team, change log. The catalogue is generated from these files;
   nobody maintains a separate spreadsheet of what the file
   "should" look like.
3. **Breaking means quarantine, never load-and-hope.** Missing or
   renamed required column, duplicated header column, malformed
   rows, type change to text, invalid or reformatted dates, new
   enum value, duplicate keys (inside the drop or against earlier
   accepted drops — a re-sent file), null-rate spike (blank and
   NULL/None tokens), volume collapse, out-of-range values, median
   (unit/currency) breach, stale or future business dates, and a
   daily drop that never lands (`missing_drop`). The drop is held
   with its findings, the owning team is alerted the same morning,
   and reports show a flagged gap. A held drop that cannot be
   sized (money column absent with no unique numeric stand-in) is
   stated as value unknown.
4. **Non-breaking loads, with a warning.** Column reordering (the
   loader reads by name, never by position), an extra nullable
   column (ignored on load), integral int→decimal widening. The
   warning is not decoration: the owner must contract the change
   or revert it, or warnings become the new normal.
5. **Meaning is part of the schema.** A file can keep every column
   and still break reports (PKR→paisa ×100, PKR→USD). Currency
   enums and median bounds on money columns exist to catch
   exactly that. Bounds are agreed per source from clean samples,
   wide enough for busy days, tight enough for a unit flip.
6. **Quarantined data is never hand-edited into the warehouse.**
   The producer fixes and re-sends, or both owners agree a new
   contract version and the drop is re-judged against it. A manual
   patch destroys the audit trail the guard exists to create.
7. **Every finding names an owner.** Contracts carry an owning
   team (producer) and a consumer (reporting). Alerts go to the
   producer owner with the check, rows and value held — "the file
   broke" becomes "your 2026-11-12 orders drop renamed
   unit_price_pkr; 55 rows held".

## How a change is approved (worked example: orders v1 → v2)

1. Producer proposes the change (new `promo_code` column, new
   status `partially_dispatched`) **before** shipping it.
2. If it ships early anyway, the guard treats it as drift: on
   2026-11-15 `partially_dispatched` appeared unapproved and the
   drop was quarantined. Approval is never retroactive.
3. Both owners agree the new contract version, with an effective
   date in the future (agreed 2026-11-17, effective 2026-11-20)
   and a change-log entry stating backward compatibility.
4. From the effective date the guard judges against v2; drops
   carrying `promo_code` load cleanly (258 loaded orders carry a
   promo code in the SAMPLE). Drops before the date are still
   judged against v1 — history is not rewritten.
5. Old versions stay in `contracts/` with `effective_to` set, so
   any historical verdict can be re-derived exactly.

## Daily operation

1. Drops land in the landing zone (one file per source per day,
   named `<source>_YYYY-MM-DD.csv`; an Excel BOM is accepted and
   values are whitespace-stripped before judging). The guard
   audits the full source × date grid, so a missing day is a
   quarantined finding, not a silent gap. Unknown or misnamed
   files fail the build cleanly with the previous warehouse and
   outputs left untouched (the warehouse is built to a temporary
   file and swapped in only on success).
2. `src/build_db.py` runs the guard, loads accepted drops to the
   warehouse by column name, writes audit/incident/quarantine/
   alert logs.
3. Breaking or warning drops raise an alert to the owning team
   (in this SAMPLE pack the alert log is simulated — no real
   email/Slack is sent; wiring a real channel is a
   client-environment step).
4. Reports read the warehouse plus `drop_audit`, so a quarantined
   day renders as a flagged gap with a reason, not a zero.
5. Re-sent fixed drops are judged fresh; the original quarantine
   record stays.

## Honest limits

- SAMPLE data, one fictional business, 30 days, CSV drops, PKR,
  whole rupees.
- The guard proves a drop matches its contract; it cannot prove
  the contract is the right promise. Owners still have to agree
  what the file means.
- A meaning change inside every bound (two similar columns
  swapped, a quietly redefined status) can pass. Contracts shrink
  the blast radius; they do not repeal the need for owners who
  talk to each other.
- Volume/median bounds tuned on 30 SAMPLE days must be re-agreed
  per client source; too tight cries wolf, too wide sleeps
  through a unit flip.
- The guard stops damage and names the owner; it does not fix the
  producer system.
- Scheduled drops only in this pack; streaming contracts are a
  different build.
