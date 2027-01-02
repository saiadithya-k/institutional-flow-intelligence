"""Global Terminal: correct numbers, fixed addresses only, owner limits, and honest messages."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings
from app.global_terminal import analytics as a
from app.global_terminal import public_data as read
from app.global_terminal.company import Companies
from app.global_terminal.markets import Markets
from app.global_terminal.panels import FUNCTIONS, Ask, Panels, parse_command
from app.global_terminal.service import GlobalTerminalService, alert_hit
from app.global_terminal.sources import MAX_BYTES, SOURCES, SourceClient, SourceError, SourceNotAccepted
from app.main import create_app
from app.security.dependencies import get_current_user
from app.security.enums import UserStatus
from app.security.permissions import permissions_for_roles
from app.security.schemas import AuthenticatedPrincipal
from tests.global_terminal_fakes import FAKE_TRANSPORT, FakeOwnPrices, FakeSec
from tests.test_surveillance_evidence import TEST_PG_URL, TEST_REDIS_URL

ALL = [c for c, s in SOURCES.items() if s.needs_acceptance]
USER = UUID("00000000-0000-0000-0000-000000000001")


def panels(accepted: list[str] = ALL, transport: httpx.AsyncBaseTransport = FAKE_TRANSPORT, own: object = None) -> Panels:
    client = SourceClient(accepted=accepted, transport=transport)
    companies = Companies(provider=SimpleNamespace(client=FakeSec()), enabled=True, client=client)
    return Panels(client=client, markets=Markets(client=client, own_quotes=own), companies=companies)


async def show(p: Panels, command: str, *, is_owner: bool = True, **options: str) -> dict:
    code, symbol = parse_command(command)
    ask = Ask(user_id=USER, is_owner=is_owner, symbol=symbol, options=options, watch=["NIFTY", "GOLD", "USDINR", "NOPE"], now=datetime.now(timezone.utc))
    return await p.run(code, ask)


def rows(panel: dict, n: int = 0) -> list[dict]:
    return [s for s in panel["sections"] if s["type"] == "table"][n]["rows"]


# --- Formulas, with the reference values of the original project ---


def test_option_formula_matches_reference() -> None:
    call, put = a.black_scholes(100, 100, 1, 0.05, 0.2, True), a.black_scholes(100, 100, 1, 0.05, 0.2, False)
    assert call["price"] == pytest.approx(10.4506, abs=1e-3)
    assert call["delta"] == pytest.approx(0.6368, abs=1e-3)
    assert call["gamma"] == pytest.approx(0.018762, abs=1e-5)
    assert call["price"] - put["price"] == pytest.approx(100 - 100 * 2.718281828**-0.05, abs=1e-5)
    assert a.black_scholes(100, 100, 0, 0, 0.2, True) is None


def test_statistics() -> None:
    day = 86400
    s = a.stats([(0, 100), (day, 110), (2 * day, 99), (3 * day, 108.9)], 252)
    assert s["total_return"] == pytest.approx(0.089)
    assert s["max_drawdown"] == pytest.approx(-0.1)
    assert s["var95"] == pytest.approx(0.08)
    x = [(0, 100), (day, 102), (2 * day, 101), (3 * day, 105), (4 * day, 104)]
    assert a.beta(x, x) == (pytest.approx(1), pytest.approx(1))
    assert a.beta(x[:2], x) == (None, None)


def test_indicators() -> None:
    rising = [float(i) for i in range(1, 61)]
    assert a.sma(rising, 20)[18:20] == [None, 10.5]
    assert a.rsi(rising)[-1] == 100
    assert a.rsi([5.0] * 30)[-1] == 50
    upper, lower = a.bollinger([5.0] * 30)
    assert upper[-1] == lower[-1] == 5
    line, signal = a.macd(rising)
    assert len(line) == len(signal) == 60
    assert line[24] is None and line[25] == pytest.approx(7)
    assert signal[32] is None and signal[33] is not None
    for f in (a.rsi, lambda c: a.ema(c, 20), lambda c: a.sma(c, 20)):
        assert f([1.0]) == [None]


def test_curve_never_overshoots() -> None:
    at = a.curve_at([0.25, 1, 2, 5, 10, 30], [4.3, 4.1, 3.9, 3.95, 4.2, 4.6], [0.25, 3, 7, 30, 40])
    assert at[0] == 4.3 and at[3] == at[4] == 4.6
    assert 3.9 <= at[1] <= 3.95 <= at[2] <= 4.2


def test_filter_language() -> None:
    data = [{"t": "A", "pe": 10, "m": 0.3}, {"t": "B", "pe": 40, "m": 0.05}, {"t": "C", "pe": 15, "m": 0.02}, {"t": "D", "m": 0.5}]

    def pick(text: str) -> str:
        return "".join(r["t"] for r in data if a.compile_filter(text, {"pe", "m"})(r))

    assert pick("pe < 20 and m > 10%") == "A"
    assert pick("pe >= 40 or (pe < 20 and m < 0.05)") == "BC"
    assert pick("") == "ABCD"
    for bad in ("pe <", "(" * 30 + "pe<1" + ")" * 30, "__import__('os')", "secret > 1", "pe < 1 pe", "x" * 501, "pe < 1; m > 2"):
        with pytest.raises(a.FilterError):
            a.compile_filter(bad, {"pe", "m"})


def test_exchange_hours_with_daylight_saving() -> None:
    by = {e.code: e for e in a.EXCHANGES}

    def at(code: str, text: str, holidays: set[date] = frozenset()) -> dict:
        return a.session(by[code], datetime.fromisoformat(text + "+00:00"), holidays)

    assert at("NYSE", "2026-12-21T15:00") == {"state": "open", "local": "10:00", "minutes": 360}
    assert at("NYSE", "2026-07-01T13:45")["state"] == "open"  # Summer time: opens an hour earlier in UTC.
    assert at("NYSE", "2026-12-25T15:00", {date(2026, 12, 25)})["state"] == "holiday"
    assert at("NYSE", "2026-12-19T15:00")["state"] == "weekend"
    assert at("TSE", "2026-12-21T03:00")["state"] == "lunch"
    assert at("NSE", "2026-12-21T03:45")["state"] == "open"
    assert at("NSE", "2026-12-21T10:00") == {"state": "closed", "local": "15:30", "minutes": 17 * 60 + 45}
    assert at("TADAWUL", "2026-12-20T09:00")["state"] == "open"  # Sunday is a working day there.


def test_commands() -> None:
    assert parse_command("nvda des") == ("DES", "NVDA")
    assert parse_command("DES NVDA <GO>") == ("DES", "NVDA")
    assert parse_command("eco") == ("ECO", None)
    assert parse_command("AAPL") == ("GP", "AAPL")
    assert parse_command("btc corr") == ("COMP", "BTC")
    assert parse_command("HP DES") == ("DES", "HP")
    for bad in ("   ", "<script> gp", "../../etc gp", "A" * 30):
        with pytest.raises(SourceError):
            parse_command(bad)


# --- Safe contact with outside sites ---


async def _fetch(transport: object, url: str = "https://data.norges-bank.no/x", **options: object) -> object:
    client = SourceClient(accepted=[], transport=httpx.MockTransport(transport))
    return await client.fetch("NORGES", url, is_owner=True, ttl=60, **options)


@pytest.mark.parametrize("url", ["http://data.norges-bank.no/x", "https://evil.example/x", "https://data.norges-bank.no.evil.example/x", "https://data.norges-bank.no@evil.example/", "https://127.0.0.1/", "https://data.norges-bank.no:8443/x", "https://user:pw@data.norges-bank.no/"])
async def test_only_listed_addresses(url: str) -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("No request may leave.")

    with pytest.raises(SourceError):
        await _fetch(never, url)


@pytest.mark.parametrize("target", ["https://169.254.169.254/latest/meta-data", "http://data.norges-bank.no/y", "//evil.example/y", "file:///etc/passwd"])
async def test_redirect_cannot_leave_the_source(target: str) -> None:
    seen = []

    def move(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": target})

    with pytest.raises(SourceError):
        await _fetch(move)
    assert seen == ["https://data.norges-bank.no/x"]


async def test_big_or_broken_answers_are_refused() -> None:
    with pytest.raises(SourceError, match="more data"):
        await _fetch(lambda r: httpx.Response(200, content=b"x" * (MAX_BYTES + 1)))
    with pytest.raises(SourceError, match="could not be read"):
        await _fetch(lambda r: httpx.Response(200, text="<html>"))
    with pytest.raises(SourceError, match="could not be read"):
        await _fetch(lambda r: httpx.Response(200, text="[" * 200_000))
    with pytest.raises(SourceError, match="redirected too many"):
        await _fetch(lambda r: httpx.Response(302, headers={"location": "/x"}))


async def test_cache_one_request_and_old_answer_after_failure() -> None:
    calls, now = [], [1000.0]

    def site(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"n": 1}) if len(calls) == 1 else httpx.Response(503)

    client = SourceClient(accepted=[], transport=httpx.MockTransport(site), clock=lambda: now[0])
    ask = lambda: client.fetch("NORGES", "https://data.norges-bank.no/x", is_owner=False, ttl=60)  # noqa: E731
    assert await asyncio.gather(ask(), ask(), ask()) == [({"n": 1}, False)] * 3
    assert len(calls) == 1
    now[0] += 61
    assert await ask() == ({"n": 1}, True)
    assert await ask() == ({"n": 1}, True)
    assert len(calls) == 2, "A failing site is left alone for a while."
    now[0] += 2 * 86400
    with pytest.raises(SourceError):
        await ask()


async def test_commercial_sources_need_acceptance_and_the_owner() -> None:
    client = SourceClient(accepted=["KRAKEN", "ALL", "NYFED"], transport=FAKE_TRANSPORT)
    assert client.accepted == {"KRAKEN"}
    client.check("KRAKEN", is_owner=True)
    client.check("NYFED", is_owner=False)
    for code, owner in (("KRAKEN", False), ("HYPERLIQUID", True)):
        with pytest.raises(SourceNotAccepted):
            client.check(code, is_owner=owner)


def test_settings_refuse_unknown_source_names() -> None:
    base = {"DATABASE_URL": TEST_PG_URL, "REDIS_URL": TEST_REDIS_URL}
    assert Settings(GLOBAL_SOURCES_ACCEPTED="kraken, finra", **base).GLOBAL_SOURCES_ACCEPTED == ["KRAKEN", "FINRA"]
    with pytest.raises(ValueError, match="unknown names"):
        Settings(GLOBAL_SOURCES_ACCEPTED="KRAKKEN", **base)


def test_no_order_or_account_addresses() -> None:
    for source in SOURCES.values():
        assert all("/" not in h and h.count(".") >= 1 for h in source.hosts)


# --- Panels ---


@pytest.mark.parametrize("code", list(FUNCTIONS))
async def test_every_command_shows_data(code: str) -> None:
    p = panels(own=FakeOwnPrices())
    first = await show(p, code)
    assert first["problems"] == [], code
    assert first["sections"], code
    for choice in first["choices"]:
        for value in choice["values"][:10]:
            other = await show(p, code, **{choice["key"]: value["value"]})
            if value["value"] == "XRP" and code == "OMON":  # Not in the sample answer.
                assert "no open XRP options" in other["problems"][0]
                continue
            assert other["problems"] == [], (code, choice["key"], value)
            assert other["sections"], (code, choice["key"], value)


@pytest.mark.parametrize("code", list(FUNCTIONS))
async def test_every_command_survives_sources_that_fail_or_change(code: str) -> None:
    for site in (lambda r: httpx.Response(500), lambda r: httpx.Response(200, json={"unexpected": [1]}), lambda r: httpx.Response(200, json=[None])):
        panel = await show(panels(transport=httpx.MockTransport(site)), code)
        assert panel["title"]


async def test_values() -> None:
    p = panels(own=FakeOwnPrices())
    wei = {r["sym"]: r for r in rows(await show(p, "WEI"))}
    assert wei["NIFTY"]["source"] == "Upstox" and wei["NIFTY"]["last"] == 26150  # The exchange price wins over the tracking price.
    assert wei["SP500"]["source"] == "Hyperliquid · Tracking"
    assert wei["SP500"]["chg"] == pytest.approx((6900 / 6850 - 1) * 100)
    assert "BTC" not in wei
    coins = {r["sym"]: r for r in rows(await show(p, "EQS", expr="", kind="crypto"))}
    assert coins["BTC"]["source"] == "Binance" and coins["BTC"]["funding_year"] == pytest.approx(0.0000125 * 24 * 365 * 100)
    watch = rows(await show(p, "MON"))
    assert [r["sym"] for r in watch] == ["NIFTY", "GOLD", "USDINR", "NOPE"]
    assert watch[3]["name"].startswith("Not found")
    found = rows(await show(p, "EQS", expr="chg > 3% and vol > 5e6"))
    assert [r["sym"] for r in found] == ["NVDA"]
    assert "not a field" in (await show(p, "EQS", expr="password > 1"))["problems"][0]
    gain = rows(await show(p, "MOST", tab="gain"))
    assert [r["chg"] for r in gain] == sorted((r["chg"] for r in gain), reverse=True)
    cross = rows(await show(p, "FXC"))
    assert next(r for r in cross if r["one"] == "1 EUR")["INR"] == pytest.approx(90 / 0.85)
    si = await show(p, "AAPL SI")
    assert si["sections"][0]["items"][0]["value"] == 40
    curve = await show(p, "YCRV")
    assert [c["value"] for c in curve["sections"][0]["items"]] == [0.6, 0.5]
    omon = rows(await show(p, "BTC OMON"))
    middle = next(r for r in omon if r["strike"] == 90000)
    assert middle["cdelta"] - middle["pdelta"] == pytest.approx(1)
    assert middle["cbid"] == pytest.approx(0.02 * 88200)
    assert all(s["type"] != "table" or len(s["rows"]) <= 750 for s in curve["sections"])


async def test_links_and_text_from_outside_are_cleaned() -> None:
    p = panels()
    for panel in (await show(p, "N"), await show(p, "N", tab="banks"), await show(p, "AAPL CF"), await show(p, "AAPL CN")):
        for r in rows(panel):
            assert r["url"].startswith("https://")
            assert "<" not in r["title"]
    assert rows(await show(p, "N", tab="banks"))[0]["title"] == "Rates & policy"
    assert read.web_url("javascript:alert(1)") == read.web_url('https://a.b/"onclick') == ""


async def test_company_filings() -> None:
    p = panels()
    forms = rows(await show(p, "AAPL CF"))
    assert forms[0]["title"] == "Results"
    assert forms[1]["url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019326000002/k%2010.htm"
    assert [f["form"] for f in rows(await show(p, "AAPL CF", form="13"))] == ["SCHEDULE 13G/A"]
    assert "not in the SEC list" in (await show(p, "ZZZZ CF"))["problems"][0]


async def test_member_sees_public_data_but_no_personal_feeds() -> None:
    p = panels(own=FakeOwnPrices())
    assert rows(await show(p, "FXC", is_owner=False))
    assert rows(await show(p, "BTMM", is_owner=False))
    wei = await show(p, "WEI", is_owner=False)
    assert rows(wei) == [] and "owner's personal use" in wei["problems"][0]
    assert rows(await show(p, "MON", is_owner=False))[0]["name"].startswith("Not found")


async def test_nothing_accepted_says_what_to_do() -> None:
    wei = await show(panels(accepted=[]), "WEI")
    assert "GLOBAL_SOURCES_ACCEPTED" in wei["problems"][0] and "https://" in wei["problems"][0]
    gp = await show(panels(accepted=[]), "USDINR GP")
    assert gp["problems"] == [] and gp["sections"][1]["line_only"] is True


def test_missing_month_gives_no_value() -> None:
    series = [(f"2025-{m:02d}-01", 100.0 + m) for m in range(1, 13) if m != 10] + [("2026-10-01", 120.0), ("2026-11-01", 122.0)]
    assert read.change_over(series, 12, percent=True) == [("2026-11-01", round((122 / 111 - 1) * 100, 2))]


def test_calendar_range() -> None:
    today = date(2027, 1, 1)
    events = [{"date": str(today + timedelta(days=d)), "time": "", "title": "x"} for d in (-9, -1, 5, 5, 400)]
    assert [e["date"] for e in read.upcoming(events, today)] == ["2026-12-31", "2027-01-06"]


# --- Alerts, layout and access ---


def test_alert_rules() -> None:
    assert alert_hit("above", 100, 90, 100, None) and not alert_hit("above", 100, 90, 99.9, None)
    assert alert_hit("below", 100, 120, 100, None)
    assert alert_hit("up", 5, 100, 105, None) and not alert_hit("up", 5, 100, 104, None)
    assert alert_hit("down", 5, 100, 95, None) and not alert_hit("down", 5, 100, 96, None)
    assert alert_hit("funding", 0.01, 1, 1, -0.0002) and not alert_hit("funding", 0.01, 1, 1, None)


@pytest.fixture
def api():
    settings = Settings(APP_ENV="testing", DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, ENABLE_BACKGROUND_WORKERS=False)
    app = create_app(settings)
    user = {"id": uuid4(), "owner": True}

    async def who() -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(
            user_id=user["id"], email="t@ifi.local", username="t", status=UserStatus.ACTIVE, is_super_admin=user["owner"],
            roles=[], permissions=set() if user["owner"] else permissions_for_roles(["VIEWER"]),
        )

    app.dependency_overrides[get_current_user] = who
    with TestClient(app) as client:
        service: GlobalTerminalService = app.state.global_terminal
        service.panels = panels(own=FakeOwnPrices())
        yield client, user, service


BASE = "/api/v1/global-terminal"


def test_api_layout_is_private(api) -> None:
    client, user, _ = api
    assert client.get(f"{BASE}/layout").json()["watch"][0] == "NIFTY"
    saved = client.put(f"{BASE}/layout", json={"watch": ["tcs", "TCS", "gold"], "commands": ["gp nvda", "eco"]})
    assert saved.json() == {"commands": ["NVDA GP", "ECO"], "watch": ["TCS", "GOLD"]}
    assert client.get(f"{BASE}/layout").json() == saved.json()
    for bad in ({"watch": ["<img>"]}, {"watch": ["A"] * 41}, {"commands": ["GP"] * 13}, {"extra": 1}):
        assert client.put(f"{BASE}/layout", json=bad).status_code in (400, 422)
    user["id"] = uuid4()
    assert client.get(f"{BASE}/layout").json()["watch"][0] == "NIFTY"


def test_api_alert_life(api) -> None:
    client, user, service = api
    assert client.post(f"{BASE}/alerts", json={"symbol": "GOLD", "kind": "above", "value": 4000}).status_code == 400
    made = client.post(f"{BASE}/alerts", json={"symbol": "gold", "kind": "above", "value": 4400})
    assert made.status_code == 201 and made.json()["state"] == "ARMED"
    for bad in ({"symbol": "GOLD", "kind": "buy", "value": 1}, {"symbol": "GOLD", "kind": "up", "value": -1}, {"symbol": "GOLD", "kind": "up", "value": "inf"}):
        assert client.post(f"{BASE}/alerts", json=bad).status_code == 422

    def price(value: float, old: bool) -> None:
        async def resolve(symbol: str, **_: object) -> dict:
            return {"sym": symbol, "last": value, "old": old}

        service.panels.markets.resolve = resolve

    state = lambda: client.get(f"{BASE}/alerts").json()[0]["state"]  # noqa: E731
    for value, old, expected in ((4399, False, "ARMED"), (4500, True, "ARMED"), (4500, False, "FIRED")):
        price(value, old)
        client.portal.call(service.check_alerts)
        assert state() == expected
    row = client.get(f"{BASE}/alerts").json()[0]
    assert row["fired_price"] == 4500 and row["seen_at"] is None
    assert client.post(f"{BASE}/alerts/seen").status_code == 204
    assert client.get(f"{BASE}/alerts").json()[0]["seen_at"]

    mine, user["id"] = user["id"], uuid4()
    assert client.get(f"{BASE}/alerts").json() == []
    assert client.delete(f"{BASE}/alerts/{row['id']}").status_code == 404
    user["id"] = mine
    assert client.delete(f"{BASE}/alerts/{row['id']}").status_code == 204
    assert client.get(f"{BASE}/alerts").json() == []


def test_api_access_and_input(api) -> None:
    client, user, _ = api
    assert client.get(f"{BASE}/panel", params={"command": "NVDA GP", "option": ["iv:1h"]}).json()["sections"][1]["type"] == "candles"
    assert client.get(f"{BASE}/panel", params={"command": "<script>"}).status_code == 400
    assert client.get(f"{BASE}/panel", params={"command": "x" * 81}).status_code == 422
    assert client.get(f"{BASE}/panel", params={"command": "GP", "option": ["a b:1"]}).status_code == 400
    assert len(client.get(f"{BASE}/commands").json()) == len(FUNCTIONS)
    user["owner"] = False
    assert client.get(f"{BASE}/alerts").status_code == 403
    assert client.post(f"{BASE}/alerts", json={"symbol": "GOLD", "kind": "above", "value": 1}).status_code == 403
    assert client.get(f"{BASE}/panel", params={"command": "BTMM"}).json()["sections"]


@pytest.mark.real_auth
def test_api_needs_login() -> None:
    settings = Settings(APP_ENV="testing", DATABASE_URL=TEST_PG_URL, REDIS_URL=TEST_REDIS_URL, ENABLE_BACKGROUND_WORKERS=False, AUTH_ENABLED=True)
    with TestClient(create_app(settings)) as client:
        for path in ("commands", "panel?command=ECO", "layout", "alerts"):
            assert client.get(f"{BASE}/{path}").status_code == 401
