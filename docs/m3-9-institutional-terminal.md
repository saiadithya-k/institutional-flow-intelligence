# M3.9: Institutional Intelligence Terminal

Status on 1 January 2027. "Tested" means automated tests plus a run of the whole app on simulated data. Nothing was tested on live market data.

## Status

| Part | State |
| --- | --- |
| Institutional Activity (watchlist only) | Built and tested, including an alert that stayed active after a restart |
| Stock Intelligence and Jury | Built and tested with test filings |
| Validation Lab: strategies and detector | Built and tested |
| Validation Lab: price prediction, learning agent | Experiments. They run, but only show a forecast if they beat simple rules on unseen data |
| Optional AI summary | Built. Not tested with a real Ollama model |
| Order Blocks | Not changed |

## Institutional Activity

- Only stocks on a watchlist are checked. Removing a stock closes its alerts.
- **Detected:** a rule fired. **Validating:** the data is fresh and reliable enough. **Confirmed:** independent detectors or timeframes agree, and there is enough history to know what is normal. **Active:** it lasted at least two separate data windows. **Resolved:** it faded, or the data went old.
- Checking the same window twice does not count as lasting longer.
- Similar evidence on both sides is shown as two-sided, not as buying or selling.
- `GET /surveillance/incidents` groups the alerts of one stock and direction.

## Stock Intelligence

Specialists: financial statements, valuation, business quality, ownership and governance, accounting risk, news and disclosures, comparison with peers, economy, and institutional activity. They use the existing calculators and stored evidence. A report is saved only when something changed. The routes are under `/intelligence/stocks`.

## Validation Lab

- Decisions use only closed bars. Orders fill at the next bar's opening price, with fees, slippage and a volume limit.
- The newest 30% of the data is kept apart and judged once.
- A strategy passes only if it also beats buy and hold and at least 95% of random entries.
- On 40 random price histories, 1 of 160 strategy tests, 0 of 40 predictions and 1 of 40 learning agents passed by luck. A pattern planted in the data was found.
- The routes are under `/research`.

## Global Terminal

`backend/app/global_terminal/` runs 40 commands over 46 free sources and returns sections that one page draws.

- `sources.py` holds the only addresses it may contact: HTTPS, fixed hosts, redirects checked at each step, 12 MB and 30 seconds at most, no address from a user. Answers are cached, and an old answer is marked.
- Commercial sources need the owner's acceptance in `GLOBAL_SOURCES_ACCEPTED`, and other users never see them.
- The screener filter is parsed, never run as code. Outside links must be web links, and CSV text cannot run as a formula.
- Eurostat's old inflation dataset stopped in December 2025, so this uses its replacement, `prc_hicp_minr`.
- Left out: Polymarket, Kalshi and Binance futures (reported as blocked in some countries), the separate paper portfolio (the app has one), and share links that hold a whole screen.
- Indian news needs no Upstox: public NSE feeds, SEBI, Google News, Mint and BusinessLine. News feeds made for personal readers are shown to the owner only. Economic Times is left out, because its publisher forbids combining its feeds.
- Announcements are sorted by fixed word rules, and the original text is always shown.
- Upstox gets one request for up to 250 stocks, at most every 10 seconds, or every minute when markets are closed. If it refuses, the last prices stay and are marked.
- Research commands (`TREND`, `RISK`, `SEAS`, `TSA`, `PAIR`, `RANK`, `PORT`, `EVTS`, `OSB`, `SIZE`) took their ideas from the QuantSkills catalogue. Its projects are GPL, so no code was copied.
- Tested with sample answers in each source's format, not with the live sites.

## Defects fixed in the earlier code

| Defect | Effect |
| --- | --- |
| `?scope=PERSONAL` worked for every role | Any signed-in user could read data meant only for the owner |
| Watchlist names did not match live data names | Watchlist stocks were never matched to their trades |
| Alerts became active at once, with made-up steps | The history of an alert was not real |
| Rules, mutes and scheduled alerts were not saved or loaded | They were lost after a restart |
| Very little history still gave high scores | About 14 random trades could score 79 out of 100 |
| Backtests left the entry fee out of a trade's profit and used later data | Results looked better than they were |
| A repeated backtest key returned another user's run | Data leaked between users |
| Quarterly growth was compared with the oldest year | Growth figures were wrong |
| SEC figures were never loaded | Fundamentals stayed empty |
| Test candles were counted as real market history | The overview said real data was ready |
| Agents ran on empty input | They reported success without checking anything |

## Database

Migrations `0030` to `0033` only add a column and tables. Going back to `0029` and forward again was tested.

## Known gaps

- NSE and BSE prices come from Upstox and are shown only. Buying and selling pressure needs a licensed feed of single trades.
- The realized profit in paper trading still leaves out the entry fee.
- Details of Form 4 and 13D filings load only through the manual ownership sync.
- Documents extracted as evidence are kept in memory only.
- The live connection sends its login token in the address (URL), which servers may log.
- Upstox names stocks by ISIN, so its data does not match watchlist names.
- Market-flow and activity views show results calculated from Binance or Alpaca trades to other roles too. Check whether the provider terms allow that before you invite anyone.
