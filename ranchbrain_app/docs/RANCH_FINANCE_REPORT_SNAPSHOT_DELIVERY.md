# Ranch Finance report snapshot delivery (DEV design)

Status: design only. This note authorizes no network endpoint, no database
migration, no Production change, and no device proof. `005_finance_persistence_foundation.sql`
stays unapplied.

## Native experience

Reports are computed on the device that holds the ledger.

- Mac and iPad keep the full Finance screens. Regular width uses a segmented
  page control, KPI text, Swift Charts, loan payoffs, cost by thing, and CSV
  export. Compact width, including Slide Over, keeps the scrolling page names.
- iPhone shows the same monthly report in one column, with menu pickers,
  compact charts, loan balances, cost by thing, and CSV export. Adding
  accounts and statements stays on the Mac and iPad.
- Apple TV shows a read-only living-room report. It does not export a file
  and does not edit a payoff.
- The statement-folder watch stays on the Mac. It reads a folder on that
  computer. iPad and iPhone import a file the person picks.

Each device currently reads only its own local JSON ledger
(`RanchOSFinanceStore.defaultPersistenceURL()`). A report on the iPhone or
Apple TV does not yet show a statement imported on the Mac.

## Snapshot the screens already share

`RanchOSFinanceReportSnapshot` version 1 is the read-only bundle:

- the version 1 monthly summary, unchanged, including its CSV
- loan payoff lines from saved snapshots only
- cost by thing for that month, plus unallocated
- the recent monthly income and expense trend

Encoding uses sorted keys and seconds since 1970. The snapshot has no
statement file, download address, account number, or credential. A suggestion
from Foundation Models is still not an accounting entry. Chart bar lengths
follow those totals. They are not a second ledger.

## Apple Intelligence and App Intents

On-device Foundation Models are used in two strictly bounded, fail-closed places:

- Vendor first-category suggestions (`RanchOSFinanceCategorizer.swift`), only
  when the vendor name alone makes the category obvious.
- Optional read-only report highlights (`RanchOSFinanceReportHighlight.swift`)
  on macOS 26+, iPadOS 26+, and iOS 26+ via `#if canImport(FoundationModels) && !os(tvOS)`.
  The highlighter reads only the snapshot's month label, totals, status line,
  and top category names. If Apple Intelligence is unavailable or throws, it
  fails closed silently to `nil` and the deterministic cards stay unchanged.
  Apple TV omits it completely.

A read-only App Intent (`ShowRanchFinanceSummaryIntent` and
`RanchOSFinanceShortcuts` in `RanchOSFinanceSummaryIntent.swift`, compiled on
macOS 15+ and iOS/iPadOS 18+ via `#if canImport(AppIntents) && !os(tvOS)`)
speaks the deterministic `statusLine`, totals, and top category from the
device's local ledger or read-only snapshot. It never posts, recategorizes, or
sends data off the device.

## Delivery path, not wired

When Andrew approves a DEV transport, the Mac that imported the statement
builds the snapshot and a phone or Apple TV reads that snapshot. The tenant
comes from the verified principal on the server, the same rule as the finance
coordinator. The client does not send a tenant id or a role.

Two shapes are enough to choose from later:

1. **Local file (implemented, read-only, no network, no DB)**: Mac/iPad can
   export `RanchOSFinanceReportSnapshot` v1 as `.json` via `.fileExporter`,
   iPhone/iPad/Mac can open a snapshot read-only via `.fileImporter` without
   touching the local ledger, and Apple TV falls back read-only to a local
   `finance-report-snapshot.json` in `Application Support/<bundleID>/` when
   the local ledger is empty. Unsupported versions and corrupt JSON fail closed.
2. **DEV server read (not wired)**: A DEV-only read of that snapshot for the
   signed-in workspace, after the existing fail-closed principal and membership
   checks.

Shape 2 is not implemented here. Neither shape applies migration `005`.
Neither shape stores raw CSV bytes.

## Device checks still to run

Compile checks are not device proof. Before calling a screen done on hardware:

- Mac: import a synthetic CSV, open Reports, export the version 1 CSV, and
  confirm the loan payoff saved on Accounts appears in the report.
- iPad, regular width: the segmented page control, the two-column report,
  the payoff field on Accounts, and CSV export.
- iPhone: the stacked report, Dynamic Type at a large size, and CSV export.
- Apple TV: Siri Remote focus from the account picker through a category and
  its vendors, with no export button.

Those runs are MISSING.

## Decisions still open

- Which transport, a local file or a DEV read, and who may open it.
- Whether the iPhone stays report-only.
- Whether to register the read-only App Intent.
- Whether an on-device highlight is wanted on top of the cards.
- When, if ever, to apply `005` on an isolated disposable DEV database. That
  remains a separate approval. Production is out of scope.
