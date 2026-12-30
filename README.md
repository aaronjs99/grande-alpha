<p align="center">
  <img src="docs/images/readme.webp" width="100%" alt="The market day as a sky. A dark mountain, drawn from the play money of a recorded demo, begins at $1,000 and ends at $999.57.">
</p>

# GRANDE Alpha

Rehearse trading rules with play money. If you approve it, let one of them trade within your limits in your own Robinhood account.
Free and open source, on your own device.

> [!WARNING]
> Experimental. No proven edge. You can lose all of it.

## Install

**Windows** 10 or 11, with Python 3.11 or 3.12. In PowerShell, in this folder:

```powershell
Set-ExecutionPolicy -Scope Process Bypass -Force
.\grande.ps1 setup
.\grande.ps1 run
```

**Android** 8 or later: [build the app](android/README.md) and read [what differs](docs/USER_GUIDE.md#on-an-android-phone).

**Command line**, after the same setup: `.\grande.ps1 cli --help`

## First use

Press **Try play money** and then **Start**. The prices are random and nobody is contacted. Before you use real money:

- **STOP** blocks new orders. It has an open [night order](docs/USER_GUIDE.md#at-night) cancelled, but no other, and does not sell.
- The **daily loss limit** ends buying for the day. It does not sell either, so a loss can grow past it.
- GRANDE trades **day and night** unless you turn the night off. Past prices showed no extra gain at night.
- **Connecting** lets GRANDE read all your Robinhood accounts. It trades only in the one you choose.
- Live trading is [not yet proven](docs/USER_GUIDE.md#implemented-behavior-and-remaining-work) with the real broker. Real orders were placed with version 0.30.2, but none at night yet.

## Documentation

[User guide](docs/USER_GUIDE.md), [Command line](docs/CONFIGURATION_CLI.md), [Research](docs/RESEARCH.md), [Results](docs/historical/README.md), [Architecture](docs/ARCHITECTURE.md), [Development](docs/DEVELOPMENT_RELEASE.md)

[Changelog](CHANGELOG.md), [Privacy](PRIVACY.md), [Security](SECURITY.md), [Support](SUPPORT.md), [Contributing](CONTRIBUTING.md), [License](LICENSE) (Apache-2.0)

Independent software, not affiliated with or endorsed by Robinhood, Alpha Vantage, ProShares, Nasdaq or any other broker, exchange or fund sponsor.
