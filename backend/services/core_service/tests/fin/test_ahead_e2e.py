"""
Finance home, money ahead: the balance line drawn from the books, and what is expected to come in and go out. Run on its own
database with the demo books.
"""
import asyncio
import datetime
import os
import tempfile
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="fin-ahead-")
os.environ.setdefault("DATABASE_URL", os.getenv("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_TMP}/fin.db")
os.environ.setdefault("WATER_STORAGE_DIR", os.path.join(_TMP, "storage"))
os.environ["ENVIRONMENT"] = "development"

import httpx  # noqa: E402

from app.core.fin_ahead import (  # noqa: E402
    average_month, collections_ahead, complete_months, daily_balances, default_safety_line, expected_date, horizons, repeat_monthly,
    usual_costs,
)
from app.api.v1.fin.ahead import brief  # noqa: E402
from app.api.v1.fin.recon_suggest import words  # noqa: E402
from app.core.module_kit import today  # noqa: E402
from app.db.fin_seed import DEMO_PASSWORD  # noqa: E402
from app.db.water_seed import DEMO_PASSWORD as WATER_PASSWORD  # noqa: E402
from app.main import app  # noqa: E402

D = datetime.date
PEOPLE = {
    "accountant": ("accountant@gwmc.gov.in", DEMO_PASSWORD), "officer": ("accounts.officer@gwmc.gov.in", DEMO_PASSWORD),
    "cashier": ("cashier@gwmc.gov.in", WATER_PASSWORD), "engineering": ("engineering.dept@gwmc.gov.in", DEMO_PASSWORD),
    "commissioner": ("commissioner@gwmc.gov.in", WATER_PASSWORD),
}


def test_ahead_rules():
    spans = horizons(D(2026, 12, 7))
    assert [h["label"] for h in spans] == ["To 31 Dec", "Three months", "To 30 April"]
    assert [(h["from"], h["to"]) for h in spans] == [(D(2026, 11, 1), D(2026, 12, 31)), (D(2026, 11, 1), D(2027, 2, 28)),
                                                     (D(2026, 10, 1), D(2027, 4, 30))]
    assert horizons(D(2027, 1, 31))[0]["label"] == "To 31 Jan" and horizons(D(2027, 1, 31))[2]["to"] == D(2027, 5, 31)
    assert complete_months(D(2026, 12, 7), 3) == ["2026-09", "2026-10", "2026-11"]
    assert complete_months(D(2026, 12, 7), 6, since=D(2026, 9, 20)) == ["2026-09", "2026-10", "2026-11"]
    assert daily_balances(Decimal("100"), {D(2026, 1, 2): Decimal("-30")}, D(2026, 1, 1), D(2026, 1, 3)) == [100.0, 70.0, 70.0]

    months = ["2026-09", "2026-10", "2026-11"]
    pay = [("sal", D(2026, 9, 3), Decimal("960000")), ("sal", D(2026, 10, 3), Decimal("962500")), ("sal", D(2026, 11, 4), Decimal("962500")),
           ("pwr", D(2026, 10, 14), Decimal("200000")), ("pwr", D(2026, 11, 14), Decimal("200000")),  # missed September
           ("ups", D(2026, 9, 9), Decimal("100")), ("ups", D(2026, 10, 9), Decimal("900")), ("ups", D(2026, 11, 9), Decimal("100"))]
    found = usual_costs(pay, months)
    assert set(found) == {"sal"}, "a cost missing a month, or swinging widely, is not usual"
    assert found["sal"] == {"amount": Decimal("962500.00"), "day": 3, "months": 3}
    assert usual_costs(pay, months[1:]) == {}, "three whole months are needed"

    assert repeat_monthly(D(2026, 12, 7), D(2027, 2, 28), 3) == [D(2026, 12, 8), D(2027, 1, 3), D(2027, 2, 3)], "a missed day comes tomorrow"
    assert repeat_monthly(D(2026, 12, 7), D(2027, 2, 28), 3, skip={"2026-12"}) == [D(2027, 1, 3), D(2027, 2, 3)]
    assert repeat_monthly(D(2026, 12, 7), D(2027, 2, 28), 31) == [D(2026, 12, 31), D(2027, 1, 31), D(2027, 2, 28)]

    assert average_month({"2026-10": Decimal("300"), "2026-11": Decimal("100")}, ["2026-09", "2026-10", "2026-11"]) == Decimal("133.33")
    ahead = collections_ahead(D(2026, 12, 7), D(2027, 1, 31), Decimal("31000"))
    assert ahead == [(D(2026, 12, 15), Decimal("24000.00")), (D(2027, 1, 15), Decimal("31000"))], "only the rest of this month"
    assert collections_ahead(D(2026, 12, 20), D(2026, 12, 31), Decimal("31000")) == [(D(2026, 12, 21), Decimal("11000.00"))]

    assert expected_date(D(2026, 12, 7), None, 7) == D(2026, 12, 14)
    assert expected_date(D(2026, 12, 7), D(2026, 12, 1), 7) == D(2026, 12, 14), "a past due date is paid soon"
    assert expected_date(D(2026, 12, 7), D(2027, 3, 25), 7) == D(2027, 3, 25)
    assert [brief(x) for x in ("Salaries and wages", "Sri Balaji Constructions (demo)", "K. Srinivas, Advocate", "Power and fuel",
                                "Patch repairs to the Hanamkonda main road")] == ["Salaries", "Sri Balaji", "K. Srinivas", "Power", "Patch repairs"]
    assert words("NEFT BANK CHARGES AND GST 12/26") == {"charges", "gst"} and words("INTEREST CREDITED ON BALANCE") == {"interest", "credited", "balance"}
    assert default_safety_line(Decimal("1181140")) == Decimal("1200000") and default_safety_line(ZERO_ := Decimal("0")) == ZERO_


class Api:
    def __init__(self, client):
        self.c, self.tokens = client, {}

    async def login(self, who):
        user, password = PEOPLE[who]
        r = await self.c.post("/api/v1/auth/signin", json={"userName": user, "password": password})
        assert r.status_code == 200, f"{who}: {r.text}"
        self.tokens[who] = r.json()["accessToken"]

    async def call(self, method, path, who, expect=200, body=None, **params):
        headers = {"X-Tenant-ID": "GWMC", "Authorization": f"Bearer {self.tokens[who]}"}
        r = await self.c.request(method, "/api/v1/fin" + path, headers=headers, json=body, params=params)
        assert r.status_code == expect, f"{method} {path} as {who} -> {r.status_code}: {r.text}"
        return r.json()


async def scenario():
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=180) as client:
            api = Api(client)
            for who in PEOPLE:
                await api.login(who)
            now = today()
            a = await api.call("GET", "/ahead", "officer")
            assert a["today"] == now.isoformat()
            assert [h["key"] for h in a["horizons"]] == ["month", "quarter", "long"]

            # the line ends today at what the cash and bank book holds
            history = a["history"]
            days = (now - D.fromisoformat(history["from"])).days + 1
            assert len(history["all"]) == days and len(history["free"]) == days and len(history["cameIn"]) == days == len(history["wentOut"])
            assert all(x >= 0 for x in history["cameIn"] + history["wentOut"])
            held = (await api.call("GET", "/dashboard", "officer"))["money"]["held"]
            assert abs(history["all"][-1] - held) < 0.01, (history["all"][-1], held)
            assert a["freeReady"] and history["free"][-1] <= history["all"][-1]
            assert abs(a["tiedToday"] - (history["all"][-1] - history["free"][-1])) < 0.01

            # what is expected: approved payables, what waits, the usual monthly costs and collections
            events = a["events"]
            groups = {e["group"] for e in events}
            assert {"due", "usual"} <= groups, groups
            assert all(e["date"] > now.isoformat() for e in events), "nothing is expected in the past"
            assert all(e["date"] <= a["horizons"][-1]["to"] for e in events)
            assert len({e["id"] for e in events}) == len(events), "each expected movement has its own id"
            assert all((e["amount"] > 0) == (e["group"] == "income" or e["what"] == "Deposit matures") for e in events if e["amount"])
            salaries = [e for e in events if e["group"] == "usual" and "alar" in e["what"]]
            assert len(salaries) >= 4 and len({e["date"][:7] for e in salaries}) == len(salaries), "one salary a month"
            assert all(e["fixed"] for e in events if e["group"] == "usual")
            assert a["safetyLine"] > 0 and not a["safetyLineChosen"]
            assert all(d["late"] == (d["date"] < now.isoformat()) for d in a["dates"])
            assert [d["late"] for d in a["dates"]] == sorted((d["late"] for d in a["dates"]), reverse=True), "late first"

            # the ledger line ends at the ledger's closing balance, and the trial balance's kinds cover every account
            bank_head = next(h for h in (await api.call("GET", "/books/cash-accounts", "officer"))["items"] if h["kind"] == "BANK")
            lg = await api.call("GET", "/books/ledger", "officer", headId=bank_head["id"])
            ln = await api.call("GET", "/books/ledger/line", "officer", headId=bank_head["id"])
            closing = lg["summary"]["closing"]["amount"] * (1 if lg["summary"]["closing"]["side"] == "Dr" else -1)
            assert abs(ln["points"][-1][1] - closing) < 0.01 and ln["points"][0][0] == lg["summary"]["from"]
            tb = await api.call("GET", "/books/trial-balance", "officer", limit=1)
            assert sum(k["accounts"] for k in tb["summary"]["byType"]) == tb["total"]
            assert abs(sum(k["net"] for k in tb["summary"]["byType"])) < 0.05, "debits and credits agree across the kinds"

            # the voucher register counts each status under the same search
            vs = await api.call("GET", "/vouchers", "officer", limit=1)
            assert vs["counts"]["ALL"] == vs["total"] and vs["counts"]["ALL"] == sum(n for s, n in vs["counts"].items() if s not in ("ALL", "DISCARDED"))
            posted = await api.call("GET", "/vouchers", "officer", status="POSTED", limit=1)
            assert posted["total"] == vs["counts"]["POSTED"] and posted["counts"] == vs["counts"]

            # the money map adds up: opening + came in - went out = held today, in total, per fund and per group
            mm = await api.call("GET", "/money-map", "officer")
            assert abs(mm["opening"] + mm["cameIn"] - mm["wentOut"] - mm["today"]) < 0.02
            assert abs(mm["today"] - held) < 0.05, (mm["today"], held)
            assert abs(sum(g["amount"] for g in mm["sources"]) - mm["cameIn"]) < 0.5 and abs(sum(g["amount"] for g in mm["uses"]) - mm["wentOut"]) < 0.5
            assert all(abs(f["opening"] + f["cameIn"] - f["wentOut"] - f["today"]) < 0.02 for f in mm["funds"])
            assert all(abs(sum(g["byFund"].values()) - g["amount"]) < 0.5 for g in mm["sources"] + mm["uses"])
            assert mm["sources"] == sorted(mm["sources"], key=lambda g: -g["amount"])
            await api.call("GET", "/money-map", "engineering", expect=403)

            # who may see it, and who may change which money is free
            await api.call("GET", "/ahead", "cashier")
            await api.call("GET", "/ahead", "engineering", expect=403)
            setup = await api.call("GET", "/ahead/setup", "accountant")
            funds = {f["code"]: f["id"] for f in setup["funds"]}
            assert setup["freeFundIds"] == [funds["GEN"]]
            await api.call("PUT", "/ahead/setup", "accountant", expect=403, body={"freeFundIds": [], "safetyLine": None})
            await api.call("PUT", "/ahead/setup", "officer", expect=400, body={"freeFundIds": ["not-a-fund"]})
            both = sorted([funds["GEN"], funds["WSF"]])
            saved = await api.call("PUT", "/ahead/setup", "officer", body={"freeFundIds": both, "safetyLine": 2500000, "payWithinDays": 5})
            assert saved["freeFundIds"] == both and saved["safetyLine"] == 2500000 and saved["payWithinDays"] == 5
            b = await api.call("GET", "/ahead", "officer")
            assert b["safetyLine"] == 2500000 and b["safetyLineChosen"]
            assert b["history"]["free"][-1] >= history["free"][-1], "more funds free, more money free"
            assert b["history"]["all"] == history["all"], "the whole line does not change"
            off = await api.call("PUT", "/ahead/setup", "officer", body={"freeFundIds": [], "safetyLine": None})
            assert off["freeFundIds"] == []
            c = await api.call("GET", "/ahead", "officer")
            assert not c["freeReady"] and c["history"]["free"] is None and not any(e["tied"] for e in c["events"] if e["group"] != "due")


def test_ahead_end_to_end():
    asyncio.run(scenario())
