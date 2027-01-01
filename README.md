# Institutional Flow Intelligence (IFI)

IFI is a private research platform that looks for signs of large, institutional buying and selling. It turns individual trades into scores, leaderboards and signals, and lets you test ideas with simulated money.

**It never places real orders.** Live trading is blocked in the code (`ENABLE_LIVE_TRADING` must stay `false`). Nothing here is financial advice.

## What it does

- **Trade pipeline:** each trade is checked, classified as buyer- or seller-started, saved, and added to 1m, 5m, 15m, 1h, 4h and 1d windows. When a window closes, IFI looks for unusual activity, scores it, compares timeframes, sectors and markets, ranks instruments and creates signals.
- **Paper trading and risk checks:** simulated orders use only prices the server saved itself, at most 15 minutes old.
- **Institutional Activity:** watches only the stocks on your watchlists for unusual buying or selling. Each alert moves from Detected to Validating, Confirmed, Active and Resolved, and shows its evidence, what was measured, what is only inferred, and what is missing. Alerts appear only in the app.
- **Stock Intelligence:** nine specialists judge the stored evidence for each watchlist stock. A Jury weighs them and shows conflicts, red flags, and what changed since the last report.
- **Validation Lab:** tests strategies, the IFI detector and two experiments (price prediction and a learning agent) on data they have not seen, with costs, and says why something failed. It never places an order.
- **Backtesting and replay** of saved data.
- **Company fundamentals, filings, exchange rates and economic data.**
- **Dashboard** with login and roles.

## Before you expect live results

Live trades are **off** until you do this:

1. Choose a source of individual trades:

   | Source | Market | Needs an account |
   | --- | --- | --- |
   | Binance | Crypto | No |
   | Alpaca (IEX, up to 30 symbols) | US stocks | Yes, API key and secret |

2. Read its terms ([Binance](https://www.binance.com/en/terms), [Alpaca](https://alpaca.markets/terms-and-conditions)) and check that they allow your use.
3. In `.env`, record that and switch it on. For Binance:

   ```env
   ACCEPTED_PROVIDER_TERMS=BINANCE
   BINANCE_ENABLED=true
   ```

4. Run `docker compose up -d backend`.

An administrator can see the state of each feed at `/api/v1/market-flow/scheduler/live-feeds`: `RUNNING`, `BLOCKED`, `ERROR` or `OFF`, with the reason.

**Indian stocks (NSE/BSE):** none of the connected sources provides individual trades for these exchanges. Upstox sends price updates, not every trade, so IFI does not calculate trade flow from it. That needs a licensed exchange feed.

## Set up

You need Docker Desktop, Node.js for the dashboard, and Python 3.12+ to run the tests.

1. Copy `.env.example` to `.env`. Never commit `.env`: it holds your keys.
2. Set `JWT_SECRET_KEY` in `.env` to a random value:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

3. Start the database, Redis and the backend:

   ```bash
   docker compose up --build -d
   docker exec ifi_backend alembic upgrade head
   docker compose restart backend
   ```

4. Start the dashboard and open <http://localhost:5173>:

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

5. Register an account on the login page. New accounts are viewers. Make yourself the administrator:

   ```bash
   docker exec ifi_backend python -m app.security.make_admin <username>
   ```

   Then sign out and in again.

If port 5432 is already in use on your computer, set `POSTGRES_PORT` in `.env`.

## Login and roles

Login is on by default. The roles are `VIEWER`, `ANALYST`, `TRADER`, `ADMIN` and `SUPER_ADMIN`; [RBAC and permissions](docs/m3-8-rbac-and-permissions.md) lists what each may do.

To use IFI without logging in, set `AUTH_ENABLED=false` in `.env`. Everyone who can reach the server then has full access, so do this only on your own computer.

## Stocks, exchanges and sectors

At startup IFI adds a [starter list](backend/app/market_data/reference/starter_list.csv) of well-known US and Indian stocks, a few US funds and the main coins, with their sectors. It adds only what is missing and never changes existing rows. To add more, edit the file and restart. A sector added while the app is running takes effect after a restart.

The sectors describe each company today and were entered by hand. Check them before you rely on a sector result.

## Updating

After getting new code:

```bash
docker exec ifi_backend alembic upgrade head
docker compose restart backend
```

If `backend/requirements.txt` changed, run `docker compose up --build -d` first. Back up the database before an upgrade (see [Backups](#backups)):

```bash
docker exec ifi_postgres pg_dump -U ifi_user -Fc -f /tmp/ifi.dump ifi_db
docker cp ifi_postgres:/tmp/ifi.dump ./ifi.dump
```

## Backups

The `backup` container saves the database once a day and keeps the newest 14 files. If the computer was off, it saves one soon after the next start. Settings in `.env`:

- `BACKUP_DIR`: the folder for the files, for example `C:/Users/you/ifi_backups/daily`. When it is empty, they go to a Docker volume.
- `BACKUP_KEEP`: how many files to keep.

Backups contain account data. Keep the folder private and outside folders that sync online, unless you want them there. They are on the same computer as the database, so copy one to another place now and then.

To restore a backup into a new database, and leave the current one as it is:

```bash
docker exec ifi_postgres createdb -U ifi_user ifi_restored
docker exec ifi_postgres psql -U ifi_user -d ifi_restored -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()"
docker cp ./ifi_auto_<date>.dump ifi_postgres:/tmp/restore.dump
docker exec ifi_postgres pg_restore -U ifi_user -d ifi_restored --no-owner /tmp/restore.dump
docker exec ifi_postgres psql -U ifi_user -d ifi_restored -c "SELECT timescaledb_post_restore()"
```

Then set `DOCKER_DATABASE_URL` in `.env` to the new database and run `docker compose up -d backend`.

Single trades are not in the backups. The results calculated from them are.

## Live trades

1. Read the provider's terms. If you accept them, add it to `ACCEPTED_PROVIDER_TERMS` (`BINANCE` or `ALPACA`) and set `BINANCE_ENABLED=true` or `ALPACA_ENABLED=true`.
2. Set `ALLOW_REGISTRATION=false`, so nobody else can create an account and see the data.

The terms are for personal use, so Binance candles and trades are shown only to the administrator. Candles are updated every minute; the first start loads 30 days. Single trades are deleted after `TRADE_KEEP_DAYS` (2 by default), because the five coins alone can add several GB a day.

## Live prices

The **Live prices** section on the Markets page and the top bar show the latest Indian and US prices. Only the administrator sees them, and they are not saved.

| Source | Shows | Needs |
| --- | --- | --- |
| Upstox | NSE and BSE stocks, NIFTY 50, BANKNIFTY, SENSEX, India VIX | Analytics token, `UPSTOX_ENABLED=true` |
| Alpaca (IEX) | US stocks, and the funds SPY, QQQ and DIA in place of the US indices | API key and secret, `ALPACA_ENABLED=true` |

Read the terms ([Upstox](https://upstox.com/developer/api-documentation/api-usage-policy/), [Alpaca](https://alpaca.markets/terms-and-conditions)). If you accept them, add the names to `ACCEPTED_PROVIDER_TERMS`, for example `BINANCE,UPSTOX,ALPACA`, and run `docker compose up -d backend`.

These are prices, not trades, so they are never used to measure buying or selling pressure. Stocks on your watchlist are included. A price shows as live only if the market traded in the last 20 minutes.

## Global Terminal

Open **Global Terminal** in the side menu, or type a command in the search box. Examples: `NIFTY GP` (chart), `AAPL DES` (company), `FXC` (currencies), `YCRV` (yield curves), `ECST` (economy by country), `ECO` (calendar), `TCS CN` (company news), `RADAR` (Indian announcements), `BTC RISK` (risk report), `HELP` (all 40 commands).

- Public sources such as central banks, the World Bank and Wikipedia work at once. No key is needed.
- Commercial sources are off at first. Open `SRC`, read the terms of each one you want, and list only those in `.env`, for example `GLOBAL_SOURCES_ACCEPTED=HYPERLIQUID,KRAKEN`. Then restart the backend. Only the owner sees them.
- Indian company news, announcements, results dates and dividends come from public NSE, SEBI and news feeds. They need no key and no Upstox.
- Indian and US stocks use your own Upstox and Alpaca keys (see Live prices).
- Prices marked **Tracking** follow the real asset but are not exchange prices. Nothing from this page is stored or used by the activity detectors.
- Price alerts are checked about once a minute while the app runs, and show only inside the app.
- The server contacts a fixed list of sites. The browser contacts only your server.

The commands and formulas follow Terminal Zero (MIT licence, see `THIRD_PARTY_NOTICES.md`).

## Company filings

Set `SEC_EDGAR_ENABLED=true`, and set `SEC_EDGAR_USER_AGENT` (a name for your app) and `SEC_EDGAR_CONTACT_EMAIL`. The SEC receives both with each request. IFI then loads new filings of the US stocks in its list once a day.

Reported figures (needed by Stock Intelligence) load after a company files a new 10-K or 10-Q. The first load covers the US stocks in the list.

## Stock Intelligence and the Validation Lab

Stock Intelligence needs stocks on a watchlist and company filings (see above). Each report is refreshed once a day, or when you press **Judge again**. A specialist without evidence gives no opinion, and with too little evidence the Jury gives no verdict. Indian stocks have no figures yet, because no connected source provides them.

The verdicts come from fixed rules, so no AI is needed. **Add AI summary** is optional: it uses [Ollama](https://ollama.com/) on your own computer (`ollama pull llama3.2:3b`), costs nothing, and cannot change the verdict.

The Validation Lab needs at least 120 saved candles for a stock. Binance candles load when the Binance feed is on.

## Exchange rates

Set `FRANKFURTER_ENABLED=true` to load daily reference rates from [Frankfurter](https://frankfurter.dev/). The first start loads one year; after that IFI looks for new rates every six hours.

## Tests

Database tests need their own database, so they never touch your real data. Create it once:

```bash
docker exec ifi_postgres createdb -U ifi_user ifi_pipeline_test
docker exec ifi_postgres psql -U ifi_user -d ifi_pipeline_test -c "CREATE EXTENSION IF NOT EXISTS timescaledb"
```

Then, from `backend/`, run `alembic upgrade head` with `DATABASE_URL` pointing to `ifi_pipeline_test`. The tests expect it on port 5433; set `IFI_TEST_DATABASE_URL` if yours is different.

```bash
cd backend && pytest -q
cd frontend && npx vitest run && npm run build
```

## Where things are

| Path | Contents |
| --- | --- |
| `backend/app/market_data/orchestration/` | The trade pipeline and its saved state |
| `backend/app/market_data/live/` | Live trade feeds |
| `backend/app/market_data/` | Providers, windows, scores, leaderboards, signals |
| `backend/app/paper_trading/`, `risk/`, `backtesting/` | Simulated trading |
| `backend/app/surveillance/` | Watchlist activity, evidence and alerts |
| `backend/app/intelligence/` | Specialists, Jury and report history |
| `backend/app/research/` | Validation Lab |
| `backend/app/entitlements/` | Which data source may be used for what |
| `backend/app/security/` | Login and roles |
| `backend/alembic/versions/` | Database changes |
| `frontend/src/` | Dashboard |
| `docs/` | Design notes and reports for each part |

API documentation is at <http://localhost:8000/docs> while the backend runs outside production mode.

## Known limits

- The new features were tested with simulated trades and test filings, not with live market data. [M3.9 status](docs/m3-9-institutional-terminal.md) lists what was checked.
- Institutional activity is inferred from trades. No source here says who traded.

- Speed in a test with 25 instruments was about 140 trades per second on one PC. A very busy crypto pair can go above that for a while; trades then wait in Redis and are processed later.
- Waiting paper orders and position values are checked every 30 seconds, so a price that is reached only briefly in between can be missed. Waiting orders do not expire.
- The list of failed events keeps the newest 10,000.
- Live trades made while the app is stopped or restarting are not loaded later. Candles are.
