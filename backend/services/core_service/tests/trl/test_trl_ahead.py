"""Renewing for several years at once, renewing by itself, reminders, and the options the Commissioner sets (SRS TRL-FR-007, 019)."""
import datetime

from trl_kit import *  # noqa: F401,F403

from app.api.v1.trl.ahead import start_years, turn_of_year
from app.api.v1.trl.jobs import remind
from app.core.trl_calc import licence_year_of, year_end, year_start
from app.db.trl_models import TrlEstablishment, TrlLedger, TrlLicenceYear, TrlNotice
from app.db.trl_more_models import TrlAutoRenewal, TrlAutoYear, TrlPrepaidYear

E = TrlEstablishment
YEAR = licence_year_of(today())
GWMC = "GWMC"


async def at(job, on):
    """Runs one nightly step as if it were that day."""
    async with AsyncSessionLocal() as db:
        out = await job(db, GWMC, on)
        await db.commit()
        return out


async def est_of(no):
    return (await rows(E, E.licence_no == no))[0]


async def balance(est, **match):
    return sum((d(x.amount) for x in await rows(TrlLedger, TrlLedger.establishment_id == est.id) if all(getattr(x, k) == v for k, v in match.items())), d(0))


def test_three_years_in_one_payment(run):
    async def steps(api):
        no = await api.licence("kirana", tradeName="Paid ahead stores", areaSqft=333)
        # a licence of the year before, not renewed yet
        await change_row(E, E.licence_no == no, status="NOT_RENEWED", valid_to=year_end(YEAR - 1))
        await change_row(TrlLicenceYear, TrlLicenceYear.establishment_id == (await est_of(no)).id, year=YEAR - 1)
        q = await api.get(f"/portal/licences/{no}/renewal", CITIZEN)
        assert [c["years"] for c in q["choices"]] == [1, 2, 3] and d(q["choices"][0]["total"]) == d(q["total"]) and q["choices"][2]["validTo"] == year_end(YEAR + 2).isoformat()
        await api.post(f"/portal/licences/{no}/renew", CITIZEN, {"mode": "UPI", "idempotencyKey": key(), "years": 4}, expect=(400, 409, 422))
        paid = await api.post(f"/portal/licences/{no}/renew", CITIZEN, {"mode": "UPI", "idempotencyKey": key(), "years": 3})
        assert d(paid["amount"]) == d(q["choices"][2]["total"])
        est = await est_of(no)
        assert est.valid_to == year_end(YEAR + 2)
        held = sorted(await rows(TrlPrepaidYear, TrlPrepaidYear.establishment_id == est.id), key=lambda p: p.year)
        assert [(p.year, p.state) for p in held] == [(YEAR + 1, "HELD"), (YEAR + 2, "HELD")]
        kept = sum(d(p.fee) + d(p.gst) for p in held)
        assert await balance(est, component="ADVANCE") == -kept, "money for a later year is held, not earned"
        mine = next(x for x in (await api.get("/portal/licences", CITIZEN))["items"] if x["licenceNo"] == no)
        assert len(mine["paidAhead"]) == 2
        # the first later year starts: it is billed and met from the advance, once
        assert await at(start_years, year_start(YEAR + 1)) == 1 and await at(start_years, year_start(YEAR + 1)) == 0
        row = (await rows(TrlLicenceYear, TrlLicenceYear.establishment_id == est.id, TrlLicenceYear.year == YEAR + 1))[0]
        assert row.outcome == "ON_TIME" and d(row.paid) == d(held[0].fee)
        assert await balance(est, component="ADVANCE") == -(d(held[1].fee) + d(held[1].gst))
        # closed before the last year: that year's money is refunded
        out = await api.change(no, kind="SURRENDER")
        assert "refunded" in out["message"]
        assert await balance(est, txn_type="REFUND") == d(held[1].fee) + d(held[1].gst) and sum([d(x.amount) for x in await rows(TrlLedger, TrlLedger.establishment_id == est.id)]) == 0
        assert {p.state for p in await rows(TrlPrepaidYear, TrlPrepaidYear.establishment_id == est.id)} == {"USED", "REFUNDED"}
        await books_agree(api)
    run(steps)


def test_a_licence_that_renews_by_itself(run):
    async def steps(api):
        good, late, risky = await api.licence("tailor", tradeName="Renews itself"), await api.licence("xerox", tradeName="Never pays"), await api.licence("workshop", tradeName="Risky garage")
        await api.post(f"/portal/licences/{risky}/auto-renewal", CITIZEN, {"on": True}, expect=409)
        await api.post("/portal/licences/TL-100001/auto-renewal", CITIZEN, {"on": True}, expect=404)
        for no in (good, late):
            said = await api.post(f"/portal/licences/{no}/auto-renewal", CITIZEN, {"on": True})
            assert said["auto"]["on"] and "by itself" in said["message"]
        off = await api.post(f"/portal/licences/{late}/auto-renewal", CITIZEN, {"on": False})
        assert not off["auto"]["on"]
        await api.post(f"/portal/licences/{late}/auto-renewal", CITIZEN, {"on": True})
        # keep the year's turn to these three
        ids = [(await est_of(n)).id for n in (good, late, risky)]
        async with AsyncSessionLocal() as db:
            await db.execute(update(E).where(E.status == "IN_FORCE", E.id.notin_(ids)).values(valid_to=year_end(YEAR + 5)))
            await db.commit()
        start = year_start(YEAR + 1)
        out = await at(turn_of_year, start)
        assert out == {"renewed": 2, "ended": 1, "lapsed": 0} and (await est_of(risky)).status == "NOT_RENEWED"
        assert await at(turn_of_year, start) == {"renewed": 0, "ended": 0, "lapsed": 0}, "running twice changes nothing"
        for no in (good, late):
            est = await est_of(no)
            assert est.status == "IN_FORCE" and est.valid_to == year_end(YEAR + 1)
        due = (await rows(TrlAutoYear, TrlAutoYear.establishment_id == ids[0]))[0]
        assert due.state == "DUE" and due.year == YEAR + 1
        q = await api.get(f"/portal/licences/{good}/renewal", CITIZEN)
        assert q["canRenew"] and q["year"] == YEAR + 1 and q["lateFee"] == 0 and q["payBy"] == due.pay_by.isoformat()
        await api.post(f"/portal/licences/{good}/renew", CITIZEN, {"mode": "UPI", "idempotencyKey": key()})
        # the one whose fee never came lapses after its last day, and is not carried on again
        assert (await at(turn_of_year, due.pay_by))["lapsed"] == 0
        assert (await at(turn_of_year, due.pay_by + datetime.timedelta(days=1)))["lapsed"] == 1
        assert (await est_of(late)).status == "NOT_RENEWED" and (await est_of(good)).status == "IN_FORCE"
        assert (await rows(TrlAutoYear, TrlAutoYear.establishment_id == ids[0]))[0].state == "PAID"
    run(steps)


def test_reminders_go_out_once_at_each_step(run):
    async def steps(api):
        no = await api.licence("salon", tradeName="Reminded salon")
        est = await est_of(no)
        async with AsyncSessionLocal() as db:
            await db.execute(update(E).where(E.id != est.id, E.status == "IN_FORCE").values(valid_to=year_end(YEAR + 5)))
            await db.commit()
        opts = await api.get("/options", COMMISSIONER)
        far, near = opts["remindDays"][0], opts["remindDays"][-1]
        assert far > near
        end = est.valid_to
        assert await at(remind, end - datetime.timedelta(days=far + 1)) == 0
        assert await at(remind, end - datetime.timedelta(days=far)) == 1 and await at(remind, end - datetime.timedelta(days=far - 1)) == 0
        assert await at(remind, end - datetime.timedelta(days=near)) == 1 and await at(remind, end) == 0
        sent = await rows(TrlNotice, TrlNotice.establishment_id == est.id, TrlNotice.kind == "REMINDER")
        assert len(sent) == 2 and all(no in n.text for n in sent)
        assert any(e["type"] == "NOTICE" for e in (await api.get(f"/establishments/{no}", OFFICER))["events"])
    run(steps)


def test_the_commissioner_sets_the_options(run):
    async def steps(api):
        now = await api.get("/options", OFFICER)
        assert not now["canChange"] and now["maxYears"] == 3
        body = {"effectiveFrom": today().isoformat(), "autoRenewal": False, "maxYears": 1, "remindDays": [30, 7], "autoPayDays": 20, "gst": {"LICENCE_FEE": 18}, "vendingFee": 150, "reason": "Council resolution for the test"}
        await api.post("/options", OFFICER, body, expect=403)
        await api.post("/options", COMMISSIONER, {**body, "gst": {"LICENCE_FEE": 40}}, expect=400)
        await api.post("/options", COMMISSIONER, {**body, "effectiveFrom": (today() - datetime.timedelta(days=1)).isoformat()}, expect=400)
        later = (today() + datetime.timedelta(days=40)).isoformat()
        saved = await api.post("/options", COMMISSIONER, {**body, "effectiveFrom": later})
        assert saved["maxYears"] == 3 and saved["startsOn"] == later, "a later date changes nothing today"
        saved = await api.post("/options", COMMISSIONER, body)
        assert saved["maxYears"] == 1 and not saved["autoRenewal"] and saved["vendingFee"] == 150 and next(g for g in saved["gst"] if g["code"] == "LICENCE_FEE")["percent"] == 18
        assert next(g for g in saved["gst"] if g["code"] == "TOWER")["percent"] == 18, "a rate not sent stays"
        q = await api.get("/portal/quote", CITIZEN, categoryId=await api.trade("kirana"), area=333, width=24)
        assert q["gstPercent"] == 18 and d(q["gst"]) == (d(q["fee"]) * 18 / 100).quantize(d("0.01"))
        no = await api.licence("kirana", tradeName="Taxed kirana", areaSqft=333)
        await api.post(f"/portal/licences/{no}/auto-renewal", CITIZEN, {"on": True}, expect=409)
        await books_agree(api)
    run(steps)
