# Development and release

Use Python 3.11 or 3.12 on Windows. `grande.ps1 setup` installs from the checkout with the
selected system Python; a persistent virtual environment is optional. The package source remains
under `scripts/`. Avoid installing development/build outputs into the tracked tree. Before a
refactor, inspect the working tree and preserve other contributors' changes.

## Repository checks

From the repository root:

```powershell
.\grande.ps1 verify
```

This runs lint, compilation and the local acceptance scenarios. `tools/verify.py` runs them; they
live by topic in `tools/acceptance/`.
There is no pytest suite, coverage service or GitHub Actions workflow. For acceptance alone,
run `python tools/verify.py`. `grande.ps1 doctor` checks readiness; add `-Full` to run this
verification too, or `-Broker` for an explicit read-only broker sign-in and data check.
The checklist covers:

- The PowerShell launcher passing named `build` and `install` options on and refusing unknown ones,
  with stand-in scripts. This step is skipped, and says so, when PowerShell is not installed.
- Offscreen desktop startup, narrow setup, empty journal and Trades without starting a worker.
- The words of the window for every state of a session, with large text too; STOP by button and keys from every page and window,
  sent before any picture; the places in all widths, the figures of Home, the ways back after an interruption; the question before closing, and approval terms that never overlap.
- Strict JSON inputs in the accepted encodings, incomplete candidate rejection and no file replaced unasked.
- Read-only records that neither initialize missing databases nor change saved files, and that
  treat a database holding only worker control as empty.
- Durable Stop, stale-start rejection and stopped state across restart.
- Broker catalog/record compatibility, private-error handling, visible storage-failure guidance,
  rejected/concurrent Start fencing and quote-only paper that leaves live authority unchanged,
  using local fixtures.
- Broker transport against a sign-in server on the local machine: token refresh, slow reads,
  lost reads and reviews that reconnect, outages, changed tools, no reconnect after Stop,
  a restarting server, two processes refreshing one sign-in, a busy sign-in port and cancelled
  sign-in. A placement is never sent after an expired sign-in, timeout, cancellation or Stop.
- Local worker control: safe error text and log, approval after revocation, typed resume and
  `broker forget`; leftover sockets and shutdown during a sign-in on non-Windows hosts.
- The live allocation engine against a synthetic broker: capped build-up and exit, exits past a
  blocked, slow or rate-limited exit, open-order and read-failure waits, uncertain placement, unusable quotes, missing
  data and warm-up limits, clock differences and order resolution.
- The night: its hours, its approval, prices of its own, whole shares, and a night order that comes to a known end whatever
  breaks around it; whole synthetic weeks with a clock that jumps.
- The Android app's answers from first look to sign-out, with a stand-in for Android: setup, approval, paper run, stop,
  alarms and the day's record. The app itself has [its own build](../android/README.md).
- A session that Android ended goes on by itself, but not after STOP at any step, a fault, sign-out, revocation, another setup,
  rule or account, the end of the approval or three short lives, nor with damaged records or beside another engine. After a
  restart or a long gap it asks first. With the real engine and a synthetic broker: it stops when another agent has traded, tells
  of an order found afterwards, and ends a resting night order.
- Quiet paper-only exit while uncertain broker context still warns until acknowledged.
- Bounded Alpaca-history pagination, cache reuse, credential-private failures, incomplete and
  cancelled-save protection, using fake HTTP responses and a fixed clock. Community history needs
  both of its options.
- Research accuracy: paper fills and exits on slow quotes, earnings key privacy, retry limits and
  rotation, daily replay trades and totals, Sortino, CSV time offsets and end-of-day cache refresh,
  using fake responses and fixed clocks.
- ETF profiles across replay, streaming paper and a restarted simulated broker. The tests
  cover every registered cadence, incomplete and stale selections, quote gaps, calendar
  boundaries, price outages, sensitivity trials and approval changes.
- Daily trend research and the decision log: no use of future prices, next-session fills, costs,
  incomplete data, append-only records and later scoring.
- Trade history from synthetic Robinhood exports: splits, fees, overlapping files, unknown costs
  kept out of totals, unchanged source files, no overwritten export and malformed files.
- A synthetic paper session through desktop controls and authenticated local IPC, chart updates,
  complete journal pagination, exact CSV export, interrupted-save protection, failure status,
  failures that stay until they are overcome, readable warnings and activity in both themes, cancelled comparisons,
  unavailable-cache recovery, local history-download controls and Stop.

All data is disposable. These checks never read the operator's profile, connect a broker,
submit an order or load an AI model. Add a regression only when it protects an important
workflow or a consequential failure; avoid rebuilding a large suite of implementation checks.
Provider-observed execution, clean-profile installation, prolonged operation, strategy results
and model accuracy remain separate evidence. Record the exact commit and local command output.

## Packaging and distribution

Build the Windows executable into `dist/GRANDEAlpha` with the selected Python, or name another one:

```powershell
.\grande.ps1 build
.\grande.ps1 build -PythonExecutable C:\Python312\python.exe
.\grande.ps1 install -Packaged
```

`install -Packaged` then points the shortcuts at that executable. `-PreparedEnvironment` is for the
release command, which has already installed the packaging tools.

Build a clean wheel outside the checkout, install it in a disposable location, and exercise the
headless command line without Qt. Then build and inspect the Windows desktop artifact with its
optional dependencies. The wheel must not include credentials, account data, generated `egg-info`,
local databases, or research datasets. A release also needs current documentation
links, a dependency and secret audit, and a check that all command examples still parse.

`scripts/windows/grande-alpha.spec` says what is packed: `GRANDEAlpha.exe`, the console program
`grande-alpha-cli.exe` with the commands of `grande.ps1 cli`, and in `_internal/licences` the licence text of every
package that they contain. A package without one fails the build. Qt has none in its wheels, so
`assets/licences` holds them: LGPL 3.0, GPL 3.0 and the parts inside Qt 6.12.1. Update `Qt-third-party.txt` with a new
Qt version. `OFL.txt` there is the licence of the typeface Ysabeau Office in `scripts/assets/fonts`. Qt's virtual keyboard is left out because it is offered under the GPL only.

The Windows builder creates a short-lived packaging
environment using only the declared desktop/runtime dependencies and packaging tools. It checks
the frozen desktop, then starts the actual packaged worker with a disposable profile and runs
paper Start → twelve fills → saved journal/CSV → shutdown → restart without resuming →
custom EMA paper run → Stop → repeat demo → abrupt owned-child termination →
restart without resuming → exit. This uses virtual money
and makes no broker or model request. Finally it audits
metadata in the frozen tree. A failed install, acceptance check or dependency audit fails the
build. The source checklist is not repeated inside packaging. Keep the installed app closed
while rebuilding. Short temporary paths accommodate Windows' default
path-length limit. The resolved versions are saved to
`artifacts/pyinstaller/resolved-requirements.txt`; shared Python packages are not upgraded.
The runtime's cryptography minimum excludes the older dependency version flagged during this
package audit. Source installations need their normal `setup` dependency update; building an
isolated executable does not repair a shared Python installation.
Check both the frozen `--version` and
`--worker --help` entrypoints; a successful executable build alone does not prove the worker was
bundled.

To repeat only the packaged paper workflow:

```powershell
python tools/verify.py --executable dist/GRANDEAlpha/GRANDEAlpha.exe
```

To check the same isolated child-process lifecycle from source:

```powershell
python tools/verify.py --source-worker
```

Both modes use temporary records and synthetic prices. Source checks do not establish frozen
executable startup. If Windows Application Control blocks an unsigned build, retain the failure
and arrange an approved signing/install route; the release remains incomplete. Source development
can continue with the existing Python environment and `grande.ps1 run`.

The local `grande.ps1 release` command builds its own fresh source distribution and wheel for
the clean release commit before preparing the unsigned archive. Ordinary `verify` does not
build distribution archives. Release installs the wheel's desktop extra into a disposable
runtime, pins that dependency closure in the audited builder, and passes that same builder to
packaging without resolving another environment. Its runtime SBOM includes desktop dependencies;
the recorded builder versions describe the tools that produced the executable. Archiving stops
if the commit or working tree changes during packaging. There is no automatic release or publication.

Version information comes from `scripts/_version.py` through package metadata. A version bump is
not proof of production readiness; installed and provider-observed acceptance remain separate work.
`1.0.0` requires a stable public contract, provider-observed execution
and recovery results, signed/distributed artifacts, and support/compliance decisions. It does
not certify profitability.

For `1.0.0`, the exact release candidate must also satisfy these product gates:

1. One coherent, accessible user journey with tested narrow and wide layouts, keyboard/focus
   behavior, and understandable recovery messages.
2. Reproducible research inputs with documented rights, point-in-time provenance, costs, and
   independent review of any performance claim.
3. Provider-observed order, partial-fill, timeout, ambiguous-submission, restart, and stop
   behavior for every supported live route, followed by an independent execution-safety review.
4. Tested install, upgrade, backup, repair, export, and uninstall behavior on clean supported
   Windows profiles, including long-running resource and disconnected operation.
5. Signed and timestamped distribution artifacts tied to a clean commit, reviewed dependencies,
   a vulnerability-response owner, and a practiced release-revocation path.
6. Documented provider permission and market-data rights for the public distribution model,
   plus qualified review of applicable consumer, privacy, financial-promotion, and tax-record
   obligations.
7. A written compatibility and deprecation policy for CLI, configuration, database, receipts,
   diagnostics, and integration contracts.

These are distribution-quality thresholds, not a profitability certificate or guarantee of
uninterrupted broker service. Source checks alone do not establish that any threshold is met.

Historical replay, paper simulation, provider-observed trading, and public deployment are
different evidence levels. Report them separately. Do not claim a live order route is safe or
profitable from a source build alone. Do not place a live order as a release exercise without the
operator's exact approval and accepted financial limits.

## Contribution workflow

Work on `master` for this checkout without rewriting collaborator history. Review an external PR
against the current package layout before incorporating it; a PR based on an older tree may need
an explicit port. Commit only reviewed source and documentation, inspect the staged diff, then push
after the available repository checks. Keep dated research results under [historical records](historical/README.md)
when superseded rather than silently repurposing their evidence.
