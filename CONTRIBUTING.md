# Contributing to GRANDE Alpha

Thank you for helping improve GRANDE Alpha. Contributions are welcome through
[issues](https://github.com/aaronjs99/grande-alpha/issues) and pull requests.

## Before you begin

- Search existing issues and pull requests before starting duplicate work.
- Use a public issue for reproducible bugs and product proposals.
- Use the [private security process](SECURITY.md) for vulnerabilities.
- Never post credentials, OAuth material, account identifiers, balances, positions, order details,
  broker receipts, tax records, licensed market data, or unreviewed diagnostics.
- Keep research and the play-money demo fully usable without a broker.

## Development setup

GRANDE Alpha supports 64-bit Windows with Python 3.11 or 3.12. The Android app builds as [android/README.md](android/README.md)
describes; it packs the same `scripts/`, so a change there can affect the phone, too.

```powershell
git clone https://github.com/aaronjs99/grande-alpha.git
cd grande-alpha
Set-ExecutionPolicy -Scope Process Bypass -Force
.\grande.ps1 setup
.\grande.ps1 verify
```

Use these wrappers for local source work: they remove generated `grande_alpha.egg-info` metadata
after installation. Direct setuptools commands may leave it behind.

Run the source application only when interactive UI testing is necessary:

```powershell
.\grande.ps1 run
```

## Engineering expectations

- Preserve the separation between research, paper trading, broker reads and autonomous
  authority.
- Default every new external connection or sensitive capability to disabled and make it separately
  revocable.
- Fail closed when account, quote, order, evidence, session, or provider state is missing or unknown.
- Never add an example or screenshot that connects to a live broker or places an order.
- Update user-facing documentation and the changelog when behavior or risk changes.
- Keep generated files, local databases, credentials, diagnostics, licensed data, and build artifacts
  out of Git.

## Check your change

The standard local check runs lint, compilation and the acceptance scenarios in one script.
They exercise desktop startup, candidate inputs, saved records, durable Stop, broker decoding,
shutdown reporting, history downloads and a paper session through local IPC. No real broker or model is contacted:

```powershell
.\grande.ps1 verify
```

For UI changes, also exercise the supported portrait and landscape layouts and attach only redacted
screenshots. For packaging changes, run `.\grande.ps1 build` and treat the result as an unsigned candidate. For changes in
`android/`, run there `./gradlew assembleDebug lintDebug`, then the tests of the page, and open the app in an emulator.

For the page alone, `python3 page/build.py` builds it without Gradle; its demo, `page/dist/demo/index.html`, opens in any
browser with a made-up engine. Its tests need Python 3.11 or later, Node, and Playwright with Chromium:

- `node page/test/unused.js` finds scripts and styles that nothing uses any more.
- `node page/test/page.js` opens every situation of the demo in many sizes, compares the words with those of the real engine and
  walks through setup, approval and STOP. `node page/test/page.js "sign-in"` runs only the tests with that in their name.
- `node page/test/strategy.js` tries the page **Strategy** with fingers, keys and wrong entries.

## Pull requests

Keep each pull request focused. Explain:

1. the user problem and proposed behavior;
2. any change to safety, privacy, evidence, or broker authority;
3. the checks and manual review performed; and
4. documentation or migration effects.

There are no GitHub Actions workflows or pytest suite. Record the local commands and their
outcomes in the pull request. Passing checks do not establish trading profitability, broker
approval, legal suitability, or release readiness.

Changes intended for the stable product should identify the capability they advance in the
[user guide](docs/USER_GUIDE.md#implemented-behavior-and-remaining-work) and preserve the
execution boundaries in the [architecture guide](docs/ARCHITECTURE.md).

Unless explicitly stated otherwise, contributions intentionally submitted for inclusion are
licensed under the repository's [Apache License 2.0](LICENSE).
