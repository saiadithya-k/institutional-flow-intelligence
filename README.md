# Institutional Flow Intelligence (IFI)

IFI is a private research platform that looks for signs of large, institutional buying and selling. It turns individual trades into scores, leaderboards and signals, and lets you test ideas with simulated money.

**It never places real orders.** Live trading is blocked in the code (`ENABLE_LIVE_TRADING` must stay `false`). Nothing here is financial advice.

## What it does

- **Trade pipeline:** each trade is checked, classified as buyer- or seller-started, saved, and added to 1m, 5m, 15m, 1h, 4h and 1d windows. When a window closes, IFI looks for unusual activity, scores it, compares timeframes, sectors and markets, ranks instruments and creates signals.
- **Paper trading and risk checks:** simulated orders use only prices the server saved itself, at most 15 minutes old.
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

If `backend/requirements.txt` changed, run `docker compose up --build -d` first. Back up the database before an upgrade:

```bash
docker exec ifi_postgres pg_dump -U ifi_user -Fc -f /tmp/ifi.dump ifi_db
docker cp ifi_postgres:/tmp/ifi.dump ./ifi.dump
```

Keep the backup private: it contains account data.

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
| `backend/app/entitlements/` | Which data source may be used for what |
| `backend/app/security/` | Login and roles |
| `backend/alembic/versions/` | Database changes |
| `frontend/src/` | Dashboard |
| `docs/` | Design notes and reports for each part |

API documentation is at <http://localhost:8000/docs> while the backend runs outside production mode.

## Known limits

- Speed in a test with 25 instruments was about 140 trades per second on one PC. A very busy crypto pair can go above that for a while; trades then wait in Redis and are processed later.
- A trade that fails can be retried only until the app restarts.
- Limit and stop orders in paper trading that do not fill immediately are not checked again later.
