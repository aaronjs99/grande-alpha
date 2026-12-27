# GRANDE Alpha

[![Python 3.11–3.12](https://img.shields.io/badge/python-3.11–3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

GRANDE Alpha is a Windows desktop app, an Android app and a command line for trading research, paper
trading and tightly limited broker execution. It runs on your own device. Research and the paper demo need
no broker account; connecting a broker and trading real money are separate steps that you approve.

> [!WARNING]
> This is experimental software, not investment advice. No included strategy has been shown to be
> profitable. Leveraged and inverse ETFs can lose all the money you put in. Live trading has not
> yet been proven end to end with the broker.

<p>
  <img src="docs/images/agent-desk.webp" width="74%" alt="The paper demo on the PC, sped up. It starts with $1,000.00 of virtual money and ends with $999.57">
  <img src="docs/images/phone.png" width="21.5%" alt="The end of the same paper demo in the Android app, in an emulator: $999.57 of virtual money">
</p>

*The same paper demo on the PC (sped up) and in an Android emulator. The prices are random numbers, and this run ended with a loss.*

## Install

You need Windows 10 or 11 and Python 3.11 or 3.12. In PowerShell, from the repository folder:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\grande.ps1 setup
.\grande.ps1 run
```

Windows blocks scripts by default; the first line allows them in this window only. After the setup you can also
double-click **Start GRANDE Alpha.cmd**. `.\grande.ps1 install` adds desktop and Start Menu shortcuts, and
`.\grande.ps1 help` lists the other tasks.

The Android app must be [built from this source](android/README.md) too. It has the same ETF rules and limits, but no rule
for single stocks. The original release was tested in an emulator with a stand-in broker.
Read [what differs](docs/USER_GUIDE.md#on-an-android-phone) first.

## First use

1. Press **Start paper**, keep the synthetic demo and confirm **Start paper**. It uses
   virtual money and contacts nobody.
2. Open **Research → Paper journal** to read the saved virtual trades.
3. To trade through Robinhood, open **Session → Broker session setup** and follow
   **Connect → Set limits → Review → Start**. It needs an active cash account that allows Agentic
   trading. You choose the account, symbols, order size, exposure and daily loss stop, and type a
   phrase to approve exactly those limits. Connecting lets the app read data of all your Robinhood accounts.

Opening the app starts nothing, and **STOP** stays visible on the desk. The [user guide](docs/USER_GUIDE.md)
explains each step.

## What it does

- **Paper trading** on synthetic prices or current broker quotes, with a saved journal.
- **Trade history** of GRANDE's live orders or your Robinhood CSV exports, read only on your device:
  realized results, trading costs of GRANDE's orders, and what the same money would have made in QQQ.
- **[ETF profiles](docs/USER_GUIDE.md#strategy-comparison)** for eight active rules and cash.
  Save a rule from a backtest and load it in paper or broker setup. Each session has separate controls.
- **Daily trend study and decision log** in the command line, which score your own views later.
- **Live stock and ETF sessions** through Robinhood, within one approved account, symbol list and
  set of limits.
- **Optional AI**, off by default: chat with a local Ollama model, comments from such a model in paper
  runs on broker quotes, or your own AI client for research. None can approve trading or place an order.

## Limits

- **Stop** blocks new orders. It does not cancel an order already sent or sell what you hold. Always
  check uncertain orders and holdings with Robinhood.
- Order handling, partial fills and recovery are tested against a simulated broker, not yet proven
  against the real one. The [capability table](docs/USER_GUIDE.md#implemented-behavior-and-remaining-work)
  lists what remains.
- Paper and historical results do not predict profit.
- There is no signed installer, scheduler, billing or paid plan.

## Documentation

| Guide | Contents |
|---|---|
| [User guide](docs/USER_GUIDE.md) | Every screen, stopping, recovery and troubleshooting |
| [Configuration and command line](docs/CONFIGURATION_CLI.md) | Settings, keys and commands |
| [Research](docs/RESEARCH.md) | Methods, data rules, costs and the AI connection |
| [Architecture](docs/ARCHITECTURE.md) | How the parts fit together and the order lifecycle |
| [Development and release](docs/DEVELOPMENT_RELEASE.md) | Checks, packaging and release requirements |
| [Historical records](docs/historical/README.md) | Dated results of earlier versions |

See also [privacy](PRIVACY.md), [security](SECURITY.md), [support](SUPPORT.md),
[contributing](CONTRIBUTING.md) and the [license](LICENSE).

GRANDE Alpha is independent software. It is not affiliated with or endorsed by Robinhood, Alpha
Vantage, ProShares, Nasdaq or any other broker, exchange or fund sponsor.
