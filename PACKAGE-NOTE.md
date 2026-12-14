# P47 — Package Note (Fiverr-ready)

**Gig title:** I will put a data contract and schema-change guard in front of your reports — breaking file changes quarantined and alerted before they load

**What the client gets:** a written, machine-readable contract for
each source file/table (columns, types, nullability, allowed
values, key, freshness, daily volume and value bounds, owning
team, version); a guard that judges every incoming drop against
the contract version in force **before** it loads; breaking
changes (renamed/dropped columns, type and date-format changes,
new enum values, duplicate keys including re-sent files, null
spikes, partial files, missing daily drops, stale re-sends, silent
unit/currency flips) quarantined — never
loaded — with an alert to the owning team naming the check, the
rows and the value held; non-breaking changes (column reordering,
extra nullable columns, safe type widening) loaded by column name
with a warning so they get contracted or reverted; an
approved-change workflow (new contract version, effective date,
both owners agree first) with a worked example; a warehouse that
only ever contains accepted drops, so reports show flagged gaps
instead of wrong numbers; and an Excel workbook + PDF report
showing every verdict.

**Honest note (in the repo, stated plainly):** this is a sample
delivery on synthetic data — Hazara Distribution Co, a fictional
wholesale distributor, 30 days, 90 daily drops across orders,
payments and inventory, with 22 drifts planted on known dates and
one approved contract change. Alerts are a simulated log; no real
email/Slack was sent. The skill and the method are real, the
business is not. The sample proves the method works: 68 accept,
5 accept-with-warning, 17 quarantined, 1,045 rows held out of the
warehouse, a PKR 10,118,844,846 paisa-valuation overstatement and
a PKR→USD payments flip both stopped before loading, and a full
independent verification suite passing, including LibreOffice
recalculation of the workbook formulas.

## Tiers (Hashir's band)

| Tier | Price | Delivery | Includes |
|---|---|---|---|
| Basic | $20 | 2 days | Contract audit for up to 3 source files: written contract per source (columns, types, enums, key, freshness, volume bounds, owner) + breaking vs non-breaking classification of your recent file changes in Excel, with the fix list |
| Standard | $65 | 4 days | Everything in Basic + the guard built on your drops (judge-before-load, quarantine, alert log), warehouse loading of accepted drops only, live-formula workbook (dashboard, catalogue, drop audit, incident/quarantine logs), 3+ charts, PDF report |
| Premium | $140 | 6 days | Everything in Standard + approved-change workflow run-book (versioning, effective dates, owner sign-off), median/unit-change bounds tuned per source, alert wiring guidance for your email/Slack, and 1 revision round |

**What's NOT included:** fixing the producer systems that send bad
files (the guard stops the damage and names the owner; producer
fixes are their IT step or a follow-on order); real-time/streaming
ingestion (this pack guards scheduled file/table drops);
guaranteeing a contract is the right business promise (owners
agree the promise; the guard enforces it); warehouse/platform
migration.

**Delivery time note:** counts from the day the client shares
sample drops per source (a few clean days plus any known bad days)
and names an owner per source — not from order placement. Volume
and median bounds are agreed from those samples before go-live, so
the guard alerts on real drift, not on normal busy days.

**Proof this service works:** this repo's SAMPLE — 90 drops judged
against 4 versioned contracts (35 promised columns), every verdict
matching the planted truth, 17 breaking drops quarantined before
loading (1,045 rows held), silent paisa/USD meaning changes caught
by median bounds and enums, an approved v2 change loading cleanly
while the same change unapproved was quarantined, a workbook whose
live formulas were recalculated in LibreOffice with zero error
values, and every headline independently recomputed from the raw
drops by the verification suite.
