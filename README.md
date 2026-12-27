# GRANDE Alpha

[![Python 3.11–3.12](https://img.shields.io/badge/python-3.11–3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

GRANDE Alpha is a Windows desktop app and command line for trading research, paper trading and
tightly limited broker execution. It runs on your own computer. Research and the paper demo need
no broker account; connecting a broker and trading real money are separate steps that you approve.

> [!WARNING]
> This is experimental software, not investment advice. No included strategy has been shown to be
> profitable. Leveraged and inverse ETFs can lose all the money you put in. Live trading has not
> yet been proven end to end with the broker.

<p>
  <img src="docs/images/agent-desk.png" width="71%" alt="Agent desk running the synthetic paper demo in the light theme">
  <img src="docs/images/agent-desk-narrow.png" width="23%" alt="The same desk in a narrow window with the dark theme">
</p>

*The paper demo in a wide and a narrow window. Prices and results are synthetic.*

## Install

You need Windows 10 or 11 and Python 3.11 or 3.12. In PowerShell, from the repository folder:

```powershell
.\grande.ps1 setup
.\grande.ps1 run
```

`.\grande.ps1 install` also adds desktop and Start Menu shortcuts, and `.\grande.ps1 help` lists
the other tasks.

## First use

1. Press **Start paper**, keep the synthetic demo and press **Start virtual paper**. It uses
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
- **Trade history** of GRANDE's live orders or your Robinhood CSV exports, read on this PC only:
  realized results, trading costs of GRANDE's orders, and what the same money would have made in QQQ.
- **Strategy comparison** of a few fixed rules against cash, after costs and on later dates.
- **Daily trend study and decision log** in the command line, which score your own views later.
- **Live stock and ETF sessions** through Robinhood, within one approved account, symbol list and
  set of limits.
- **Optional AI**, off by default: chat with a local Ollama model, or connect an AI client for
  research. Neither can approve trading or place an order.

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
