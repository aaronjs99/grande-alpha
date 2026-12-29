# Privacy

GRANDE Alpha is local-first. The project does not operate a telemetry, analytics, advertising, or cloud-sync service.

## Data stored locally

Configuration, receipts, research runs, paper fills, market observations, downloaded history and logs are stored under `%LOCALAPPDATA%\GRANDEAlpha`. The desktop theme is stored in the current user's application settings.

**Trade history** reads GRANDE's own live orders and the Robinhood CSV files you choose on this PC. It uploads nothing, stores no copy, and saves a closed-lots file only when you export one. `research decisions` keeps your decision log in a local database.

Credentials are kept outside those files, in the system credential store (Windows Credential Manager): the Robinhood sign-in, optional Alpaca and Alpha Vantage keys, and a token that authenticates the desktop to its local worker. Alpaca and Alpha Vantage keys can come from environment variables instead.

The Android app keeps the same records in its private storage, which other apps cannot read and Android does not back up. The Robinhood sign-in is encrypted there with a key from Android's keystore. Removing the app deletes all of it. To sign in, you send Robinhood's link to a PC and the address of the last page back, by mail or another way you choose. Whoever carries them can read them, but the code in that address works once and only on that phone.

Live sessions delete quotes that are more than seven days old, and on the phone also such entries in the list of checks. Nothing else is pruned automatically: all other records and downloaded history stay until you remove them. Records may be needed for audit or tax purposes, so apply your own retention and backup policy.

## Data sent to third parties

Opening the desktop or the Android app, or using the synthetic demo or a local file, sends nothing. Each service below is contacted only after the action shown.

| Service | When | What is sent |
|---|---|---|
| Robinhood (`agent.robinhood.com`) | **Connect**, broker commands, and any session or paper run that uses broker quotes | Sign-in, account and market-data requests; orders only from an approved live session. The provider may expose several accounts even though writes are restricted to the Agentic account. |
| Alpaca (`data.alpaca.markets`) | **Download** in the window **Get prices** (Menu → Compare), or `--source alpaca` | QQQ/TQQQ/SQQQ, interval and date range, with your Alpaca key and secret |
| Yahoo chart data (`query1.finance.yahoo.com`, unsupported) | **Get prices** after **Trades → Compare with QQQ** or **Update QQQ**; on the phone **Trades → Compare with QQQ**; `research daily download` with `--allow-market-data` and `--acknowledge-community-data`; or `--source remote` or `--source full-daily` with the same options | Symbol, interval and date range |
| Alpha Vantage (`www.alphavantage.co`) | `data earnings fetch`, and live mixed sessions when a key is configured | Stock symbol, dataset name and your key |
| BBC, CNBC, CoinDesk and Federal Reserve feeds | Broker-quote paper with **Read public news headlines**, or the same option through research MCP | An ordinary feed request without symbols or account data |
| Bluesky public search | Broker-quote paper with **Read public Bluesky posts, unverified**, or the same option through research MCP | Up to eight research symbols |

These services also see your IP address, as with any web request. Account identifiers and balances go only to Robinhood.

- The separately optional **Ask a local Ollama model for advice** sends research briefs, symbols, numeric market observations and enabled news or social excerpts
  to the loopback Ollama service only while a run on broker quotes is active. GRANDE does not send account
  balances, account IDs, positions, or credentials to the model. Ollama's configuration controls
  further processing. GRANDE checks installed-model metadata and rejects cloud-routed and
  embedding-only models before sending prompts. A conservative RAM check may leave AI unavailable.
  Stop the paper session to end these requests.
- The optional **research MCP connection** shares research prompts, symbols, timestamped
  numeric observations, worker status, and proposal labels with a compatible local AI client.
  That client's provider may process data it receives. The bridge does not expose account
  identifiers, balances, positions, orders, credentials, or broker-write tools. The client may
  change research prompts/universes and start or stop analysis; it cannot grant trading authority.
  Access starts off on every worker launch and must be explicitly enabled again after revocation.
  Already shared data cannot be recalled. Applied prompts appear in local research receipts;
  do not include secrets. See [research MCP controls](docs/RESEARCH.md#agent-research-prompts-and-local-mcp).
- **Ask your team**, the chat, sends up to four trimmed conversation messages and a bounded virtual-paper snapshot to
  local Ollama only after Send. The snapshot includes paper metrics, module stages and recent
  research handoffs, with no broker account identifiers, real balances/positions/orders,
  credentials, source documents or local paths. It cannot apply settings or start sessions.
  Cancel stops the local wait; server-side generation may finish later. Clear removes this
  window's conversation. AI is off by default and neither opening chat nor model discovery loads
  a model. No model downloads or cloud fallback are performed.
- Opening external documentation uses the system browser and is governed by the destination's privacy policy.

## Sharing output

There is no diagnostic export, and command output and logs are not redacted for sharing. `session status` output includes the full account number of a reviewed session and an amount of its cash (`spare_cash`), and logs can contain account or order details. A `worker.log` written before version 0.24.0 can also contain your Alpha Vantage key: delete old logs, and consider replacing the key. Review and redact any output before sharing it.

## Revocation and deletion

- **Stop** ends new submissions and paper research. `session revoke` also removes the approval for the reviewed account.
- `research mcp disable` closes the research connection.
- `broker forget` removes the stored Robinhood sign-in from this computer. It refuses while a worker is running, so stop and exit first. It does not revoke access at Robinhood; do that in your Robinhood account.
- `data earnings key-delete` removes the stored Alpha Vantage key.
- Remove saved Alpaca keys by deleting `GRANDEAlpha.AlpacaMarketData` in Windows Credential Manager.
- On the phone, **Sign out** under **Settings** removes the stored sign-in, and **Withdraw the approval** in the **Details** of **Live** removes the approval. Neither revokes access at Robinhood.

To delete local application data, stop the worker and close the app, back up any records you need, and remove `%LOCALAPPDATA%\GRANDEAlpha`. This does not remove stored credentials, or files you saved elsewhere.

Privacy questions should use the channel described in [SUPPORT.md](SUPPORT.md). Do not include credentials, full account numbers, tax documents, or unredacted command output in a public issue.
