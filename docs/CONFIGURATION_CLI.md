# Configuration and command line

Run commands from the repository root with `py -3.11 -m grande_alpha.cli` or
`.\grande.ps1 cli`. The core command line does not import Qt. Use `--help` at each level for the
complete option list. The five top-level groups are `broker`, `data`, `research`, `session` and
`records`.

## Configuration and secrets

The limits of a session live in a separately approved candidate file and require an explicit account, universe,
financial caps, quote freshness, and loss-recovery policy. The mixed candidate template has no
dollar defaults. The desktop saves its limits in one file, `session-candidate.json`, and requires review before
Start.
Never store an API key, OAuth token, or account password in configuration or the repository.
Candidate, research-input and manifest files must not hold duplicate JSON fields or nonfinite values;
UTF-8 files with or without a byte-order mark, and UTF-16 files with one (as written by Windows
PowerShell's `>`), are accepted.

The Alpha Vantage key can be stored with a hidden prompt:

```powershell
.\grande.ps1 cli data earnings key-set
.\grande.ps1 cli data earnings key-status
```

`data earnings fetch` caches successful raw responses and reserves one local quota unit *before*
each external request. The default is at most 25 attempts in a rolling 24-hour window, with a
12-hour cache. A failed request still consumes its reservation. The live worker waits an hour
before repeating a failed request and asks for the least recently requested data first, so later
symbols also get a turn. This is a local safeguard, not a provider guarantee. Exact future earnings
consensus must be captured before the announcement; old post-event estimates cannot be relabeled as pre-event evidence.

`data earnings add-report` enters a published report for a live session, from the estimate, result and prices
that sessions have saved; see [single stocks](USER_GUIDE.md#single-stocks). `--database` is needed only if the
session uses another earnings database than the one that the desktop suggests.

`broker forget` removes the stored Robinhood sign-in from this computer and reports whether there
was one. It refuses while the worker is running and does not revoke access at Robinhood; remove that
in your Robinhood account settings.

## Research and records

```powershell
.\grande.ps1 cli research portfolio template
.\grande.ps1 cli research sandbox run --help
.\grande.ps1 cli data audit --help
.\grande.ps1 cli records status
.\grande.ps1 cli records receipts --limit 20
.\grande.ps1 cli records notifications --unread
.\grande.ps1 cli records upgrade-execution-store --audit C:\private\GRANDEAlpha\grande_alpha.db --legacy-equity C:\private\GRANDEAlpha\equity_v1.db --backup-dir C:\private\GRANDEAlpha\upgrade-backups
```

Daily research and the decision log (see [research](RESEARCH.md#daily-trend-research)):

```powershell
.\grande.ps1 cli research daily download --allow-market-data --acknowledge-community-data
.\grande.ps1 cli research daily state --dataset C:\path\printed\by\download.json
.\grande.ps1 cli research daily compare --dataset C:\path\printed\by\download.json --output C:\private\daily-report.json
.\grande.ps1 cli research daily compare --dataset C:\private\daily-prices.csv
.\grande.ps1 cli research decisions record --symbol TQQQ --stance long --note "Reason"
.\grande.ps1 cli research decisions record-plan --input C:\private\plan.json
.\grande.ps1 cli research decisions score --csv C:\private\prices.csv
.\grande.ps1 cli research decisions report
.\grande.ps1 cli research decisions list
```

Only `daily download` uses the network, and both of its flags are required each time. `--output`
never overwrites a file. `daily state` and `daily compare` read a saved download or your own `.csv`
with `date,symbol,open,high,low,close` columns and a QQQ, TQQQ and SQQQ row for every session, for
example `2025-01-02,QQQ,100.00,101.00,99.00,100.50`; [research](RESEARCH.md#daily-trend-research)
lists its rules. Decisions are kept in `decision-outcomes.db` in the local data folder;
`report` and `list` open it read-only.

Research targets and replay fills are not broker orders. Saved activity and
notifications remain local. `records notifications --unread` reads the on-device inbox;
`--ack <id>` acknowledges one entry. GRANDE Alpha sends no notification email. See
[research](RESEARCH.md) for data provenance and cost assumptions.

CSV timestamps need a UTC offset, such as `2026-01-06T14:30:00Z`, or epoch seconds. Replay rejects
times and dates without one, and a file that repeats a symbol and time with different values;
`data audit` reports such a file as not ready.

Records lists, status and evidence inspection open existing databases read-only. Missing records
stay absent, and incompatible databases report an error instead of being initialized or migrated.
Acknowledging a notification and saving research remain explicit writes.

`records trades` reports realized results of GRANDE's own live trades or, given files, of your
Robinhood account-activity CSV exports:

```powershell
.\grande.ps1 cli records trades
.\grande.ps1 cli records trades C:\private\2024.csv C:\private\2025.csv --by month
.\grande.ps1 cli records trades C:\private\2025.csv --lots-csv C:\private\closed-lots.csv
.\grande.ps1 cli records trades C:\private\2025.csv --prices C:\path\to\yahoo-daily-2026-12-24.json
```

Without a file, the report covers the fills that GRANDE recorded for its live orders, and their
trading cost: the difference between each fill and the middle of the last bid and ask that GRANDE
read before the order, with fees. That quote can be some seconds old, so price moves count too, and
a few fills say little. Fills from before version 0.25.0, and those of an order whose reply was
lost, have no saved quote, so their cost is not measured.

`--prices` takes a file from [`research daily download`](RESEARCH.md#daily-trend-research), or a daily
price CSV of the same form, and adds what the money of each closed lot would have made in QQQ, from the
close of the day you bought to the close of the day you sold. Dividends are left out and a same-day
trade counts as zero for QQQ. Lots outside the price file are counted and not compared.

Pass every export of **one** account, ideally from its opening and as downloaded, not cut or merged;
rows repeated in overlapping files are counted once, even when a description or number format
changed. If the file that ends later lacks a share row the other has for dates they share, or each
lacks one of the other's, repeated and separate trades cannot be told apart, so every symbol traded
on the differing dates is left out; one export that covers every date they share and ends no earlier
than either file settles it. `--by` accepts `symbol`, `month`, `year` or `holding`, and `--json`
prints the full report. Sales are matched
first-in, first-out and use the net amount, so sale fees are included. A result is one symbol's
sales on one day, because the export has no times. When the files do not prove the cost (transferred
shares, sales larger than the recorded shares, unclear splits), the sales are listed as excluded and
stay out of every total. After a spin-off the parent's cost is not reduced, which is listed as a
problem. An unreadable row, a share movement with no quantity or paid for in cash,
or half of a reverse split is listed as a problem, and that symbol's results are all left out.
Shares bought before the first row are noticed only when a sale exceeds the recorded shares, so a
partial history can still give wrong results. The command only reads: it contacts no
broker and writes nothing except a new `--lots-csv` file, which never
replaces an existing one. The report is printed first; a failed save still exits with code 2.
Options, dividends and wash sales are not included; this is not a tax record. Robinhood does not
document the export's codes, so compare the open positions it lists with your account.

`research sandbox run` uses made-up prices by default; `--source csv` reads a local file. `--source alpaca` downloads once and
needs `--allow-market-data`. `remote` and `full-daily` read Yahoo's
unsupported service and also need `--acknowledge-community-data`. `--no-save` skips the records database.
Missing sandbox settings use defaults. An invalid `sandbox_config.json` is refused and left as it is, never replaced by another
rule. Counts must be integers, switches true or false, and numbers finite.

The separate `grande_alpha.research.agent_mcp` module is a local stdio research interface, not a
broker session runner. It cannot place orders or grant authority and needs explicit per-worker-session
enablement in the desktop or `research mcp enable` CLI command. Configure the compatible client
with that module and the local bridge path shown by `research mcp status`; do not expose the bridge
file or server as a public network endpoint. See
[Agent research MCP](RESEARCH.md#agent-research-prompts-and-local-mcp).
The execution-store upgrade is an explicit offline operation for existing journals, not a startup
migration. Stop the local worker first. The command refuses to run while the worker's application
lock is held, retains snapshots of both databases, and never creates missing source journals.

## ETF profiles

Use a new filename for the profile. This example stays local, uses synthetic prices and
prints an incomplete, unapproved broker setup. The JSON contains only the signal rule.

```powershell
.\grande.ps1 cli research strategies list
.\grande.ps1 cli research strategies profile opening_breakout --interval 1m | Out-File -Encoding utf8 -NoClobber .\breakout-1m.json
.\grande.ps1 cli research sandbox run --source demo --days 2 --strategy-file .\breakout-1m.json --no-save --json
.\grande.ps1 cli session candidate-template --strategy-file .\breakout-1m.json
```

Use a matching 1m file for the next example, or generate a 5m profile for 5m data.
Omit `--strategy-file` on **compare** to test the catalog. Use `--interval quotes` for
`qqq_momentum`. Its historical inputs are sampled bar closes.

```powershell
.\grande.ps1 cli research strategies compare --dataset .\history.json --strategy-file .\breakout-1m.json
.\grande.ps1 cli research sandbox run --source cache --dataset .\history.json --strategy-file .\breakout-1m.json --no-save --json
```

The following commands use the local worker. Start a new virtual session only when no
other session is active. `--source broker_quotes` requires an already connected worker.
The demo can finish before Stop. Stop does not clear saved records.

```powershell
.\grande.ps1 cli research paper start --source demo --strategy-file .\breakout-1m.json --starting-cash 1000 --order-notional 100
.\grande.ps1 cli research paper status
.\grande.ps1 cli research paper stop
```

For sandbox and evidence runs, choose either `--strategy NAME` or `--strategy-file PATH`.
The file freezes the parameters and cadence, while risk settings remain local to the mode.
A profile import refuses unknown fields, incomplete values, duplicate keys, incompatible
versions and files over 8 KiB. Approval, credentials and account limits belong outside it.

## Session commands

There is one live route: the mixed stock/ETF worker. Print an unfilled candidate, supply your
own account, symbols, limits, and earnings database, then review and approve the exact scope:

```powershell
.\grande.ps1 cli session candidate-template
.\grande.ps1 cli session run --candidate C:\private\candidate.json --authorization C:\private\authorization.json --earnings-database C:\private\earnings.db
.\grande.ps1 cli session status
```

The runner requires `--candidate`, `--authorization`, and `--earnings-database`. It uses internal broker-quote and stored-earnings inputs;
there is no manually refreshed research-file argument. `--poll-seconds` sets the time between
strategy checks. The default is 5 seconds and the maximum is 360 seconds. A rule that reads bars needs two
checks in each bar: at most 30 seconds with 1-minute bars and 150 with 5-minute bars.
Version 2 setup files include `strategy`, one of the [rules for real money](RESEARCH.md#strategy-comparison). Version 1
always means the default rule, Recent move. Version 3 adds `night` to `scope`: true lets the setup trade
[at night](USER_GUIDE.md#at-night) too. Versions 1 and 2 trade in the day only. `session candidate-template` prints version 3
with the night on.
Approvals from earlier rule revisions need a fresh review. First authorization displays the exact
account, universe and limits and requires a typed phrase in an interactive terminal. It may be
approved before the market opens. The command starts a user-owned hidden worker. Closing the
starting terminal does not prove that worker stopped. Source implementation does not establish
installed Windows or provider-observed readiness. Do not deploy it unattended until the remaining
acceptance items in the [capability matrix](USER_GUIDE.md#implemented-behavior-and-remaining-work)
are complete.

Use `session stop` to fence new submissions. It has an open night order cancelled, and no other;
`orders_cancelled` is true only once Robinhood's order list has shown it.
`session status` reports JSON: exit `0` means a worker response was received, and exit `1`
means the worker was unreachable. The latter reads the existing control database in read-only
mode and reports `running: null`, `connected: null`, `recorded_running`, `local_stop_recorded`, and recovery guidance.
An absent or unreadable record never becomes a successful stop or a connected broker. Unexpected
command failures still return exit `2`. A fallback `session stop` returns `stopped: true` only after
committing a fence to a valid existing record, with `worker_reachable: false` and
`broker_verified: false`; it does not create or migrate a database.
Use `session status`, `session review`, `session authorize`, `session start`, and `session shutdown`
to control that worker from another terminal; `session stop` writes a durable local
stop fence even if worker communication fails. `research mcp enable|disable|status` controls the
separate read-only research bridge.
Use `session revoke` to stop and revoke the exact account permit. `session recovery-ack` clears a
manual recovery pause; it does not reset that trading day's loss.
`session resolve-order` lists orders whose outcome is unresolved; run `session connect` first. A
session settles such an order itself, so you need this only if it ended because the signs stayed unclear. With
a reference, it looks at broker orders and holdings afresh while trading is stopped. It shows the one
order that fits, which you take over by typing `TAKE <ref>`, or records that the broker has none after
`RESOLVE <ref>`. Both need an interactive terminal. It records none before the order is one minute old, a
night order 15 minutes, and one that Robinhood accepted a day.
Exit `1` means the broker evidence did not allow it; the reasons are printed and nothing changes.

`session connect`, `session review` and `session run` never continue a live session left running by
a crash or restart: they refuse to start the worker until you use `session stop` or `session resume`.
`session resume` shows the saved account and scope, requires a typed phrase in an interactive
terminal, then starts the worker with recovery. If a worker is already reachable it only reports
status. Exit `0` means a live session is marked running; follow it with `session status`, because the
permit and account lease are still checked, and an unresolved order is settled, after the worker starts. While Robinhood cannot
be reached, the worker waits and tries again until `session stop` or the end of the approved time.

Worker errors show GRANDE Alpha's own guidance, including which broker field it could not use. A
failure that could quote broker, credential or file text is reported by type only; `worker.log` in
the data directory records its operation and location. The broker library's own log lines, which can
quote broker replies, are left out of `worker.log`.

## Command migration

The previous top-level command spellings were removed. This table maps the common actions; use
the new group help for less common research options.

| Before | Now |
|---|---|
| `portfolio plan` | `research portfolio plan` |
| `sandbox run` | `research sandbox run` |
| `evidence run` | `research evidence run` |
| `earnings fetch` | `data earnings fetch` |
| `data earnings record-fact`, `normalize`, `verify-event`, `import-event` | `data earnings add-report` |
| `engine inspect-broker` | `broker inspect` |
| `session run --mode shadow --strategy etf` | Retired; use `research sandbox run` for offline replay |
| `session run --mode attended --strategy etf` | Retired; there is no attended order route |
| `session run --mode autonomous --strategy mixed` | `session run` with candidate, authorization, and earnings paths |
| `session autonomous-template` | `session candidate-template` |
| `config …` | Removed; give `--allow-market-data` for each download |
| `data runtime-trace …`, `research qualification-check` | Removed |
| `session authorization-revoke` | `session revoke` |
| `session loss-recovery-ack` | `session recovery-ack` |
| `engine stop` | `session stop` |
| `status`, `runs`, `receipts`, `notifications` | `records <name>` |

Configuration file formats and execution permissions are independent of CLI spelling. Renaming a
command never migrates an account, widens an approval, or establishes live readiness.
