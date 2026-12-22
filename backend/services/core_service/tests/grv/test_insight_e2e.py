"""
End-to-end tests of information, self-service and insight (Module 3, SRS GRV-FR-025 to 030), one test per process, against a
fresh database. The app starts once; each test works through the HTTP API with real sign-ins.

Run from backend/services/core_service:
    python -m pytest tests/grv/test_insight_e2e.py -q
"""
import datetime

# sets the throwaway database and storage before the app is imported
from test_closure_e2e import AT, file, fix, photo, run, step  # noqa: F401  (run is a fixture)
from test_grv_e2e import AE_ELEC, AE_ROADS, ANITHA, CALL, CITIZEN, COMMISSIONER, CSC, EE, G, HEALTH, NODAL, SANITARY, WARD14, backdate  # noqa: F401


async def owner_mobile(upin):
    from sqlalchemy import select
    from app.db.ptx_models import PtxParty, PtxProperty
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(PtxParty.mobile_number).join(PtxProperty, PtxProperty.id == PtxParty.property_id)
                               .where(PtxProperty.upin == upin, PtxParty.role == "OWNER", PtxParty.is_current.is_(True)))


def test_status_queries_across_modules(run):  # GRV-FR-025
    async def steps(api):
        # a citizen's own things, from every module at once, with what needs them first
        mine = await api.get("/status/mine", CITIZEN, limit=100)
        assert {x["moduleCode"] for x in mine["items"]} == {"PTX", "WTR", "TRL", "BPM", "FNC", "GRV"}
        order = [(x["finished"], not x["needsYou"]) for x in mine["items"]]
        assert order == sorted(order) and mine["totals"]["open"] + mine["totals"]["finished"] == mine["total"]
        assert mine["totals"]["amountDue"] == sum(x["amountDue"] or 0 for x in mine["items"]) > 0
        assert not any(k.startswith("_") for x in mine["items"] for k in x), "who holds it and their mobile stay on the server"
        licence = next(x for x in mine["items"] if x["kind"] == "LICENCE" and x["amountDue"])
        assert licence["overdue"] and "Renew for" in licence["text"]
        found = await api.get("/status/mine", CITIZEN, search=licence["number"])
        assert [x["number"] for x in found["items"]] == [licence["number"]]
        assert all(x["finished"] for x in (await api.get("/status/mine", CITIZEN, state="finished"))["items"])

        # it is live: a complaint shows the moment it is filed, and says so when it is fixed
        no = await file(api, "Garbage not lifted near the water tank since Friday.")
        now = await api.post("/status/find", {"number": no.lower()}, CITIZEN)
        assert now["kind"] == "COMPLAINT" and "to be fixed by" in now["text"] and not now["needsYou"]
        await fix(api, no)
        assert (await api.post("/status/find", {"number": no}, CITIZEN))["needsYou"]

        # the desk finds anyone's by number, and sees enough to check who is asking
        theirs = next(x for x in (await api.get("/status/mine", ANITHA, limit=100))["items"] if x["moduleCode"] == "PTX")
        seen = await api.post("/status/find", {"number": theirs["number"], "channel": "CALL_CENTRE"}, CALL)
        assert seen["holder"] and seen["mobileMasked"].startswith("*") and seen["amountDue"] == theirs["amountDue"]
        assert "No record" in (await api.post("/status/find", {"number": "NOT-A-NUMBER"}, CSC, 404))["detail"]
        await api.post("/status/find", {"number": theirs["number"]}, SANITARY, 403)
        await api.get("/status/mine", NODAL, 403)

        # another citizen needs the registered mobile; a wrong one gives the same answer as a number that does not exist
        wrong = await api.post("/status/find", {"number": theirs["number"], "mobile": "9000000001"}, CITIZEN, 404)
        assert wrong == await api.post("/status/find", {"number": "GWMC-P-99999999", "mobile": "9000000001"}, CITIZEN, 404)
        right = await api.post("/status/find", {"number": theirs["number"], "mobile": await owner_mobile(theirs["number"])}, CITIZEN)
        assert right["text"] == theirs["text"] and "holder" not in right
        for _ in range(8):
            await api.post("/status/find", {"number": theirs["number"], "mobile": "9000000001"}, CITIZEN, 404)
        assert "Too many" in (await api.post("/status/find", {"number": theirs["number"], "mobile": "9000000001"}, CITIZEN, 400))["detail"]
        mine = (await api.get("/status/mine", CITIZEN, limit=1))["items"][0]["number"]
        assert (await api.post("/status/find", {"number": mine}, CITIZEN))["number"] == mine, "their own number still opens"
    run(steps)


def test_knowledge_base_and_assistant(run):  # GRV-FR-026
    async def steps(api):
        async def ask(text, user=CITIZEN, language="en"):
            return await api.post("/chat", {"text": text, "language": language}, user)

        # the assistant answers from the person's own records, live
        due = await ask("How much do I owe?")
        mine = await api.get("/status/mine", CITIZEN, limit=100)
        assert due["kind"] == "MINE" and len(due["things"]) + due["more"] == sum(1 for x in mine["items"] if x["amountDue"])
        number = due["things"][0]["number"]
        for words, module in (("How much property tax do I owe?", "PTX"), ("how much is due on my trade licence", "TRL")):  # about the service named, and no other
            told = await ask(words)
            assert told["kind"] == "MINE" and len(told["things"]) == sum(1 for x in mine["items"] if x["amountDue"] and x["moduleCode"] == module), told
            assert all(x["moduleCode"] == module for x in told["things"]) and (told["things"] or "nothing to pay" in told["text"])
        one = await ask(f"what about {number.lower()} please")
        assert one["kind"] == "STATUS" and one["things"][0]["number"] == number and "_mobile" not in one["things"][0]
        assert (await ask(f"status of {number}", ANITHA))["kind"] == "NONE", "never someone else's"

        # from the articles, in the language asked
        paid = await ask("How do I pay my property tax?")
        assert paid["kind"] == "ARTICLE" and paid["article"]["moduleCode"] == "PTX" and paid["text"] == paid["article"]["bodyEn"]
        papers = await ask("what papers to change the name on my house")
        assert papers["article"]["kind"] == "CHECKLIST" and len(papers["article"]["documents"]) == 5
        telugu = await ask("ఆస్తి పన్ను ఎలా చెల్లించాలి?")
        assert telugu["language"] == "te" and telugu["articleId"] == paid["articleId"] and telugu["text"] == paid["article"]["bodyTe"]

        # a problem is not a question: it goes to the complaint form, already sorted
        assert (await ask("Garbage not collected in our street for three days"))["categoryCode"] == "GARBAGE"
        assert (await ask("మా వీధిలో వీధి దీపం పనిచేయడం లేదు"))["categoryCode"] == "LIGHT_OUT"

        # what it cannot answer it says so, and the content team gets it
        lost = await ask("Is the zoo open on Mondays?")
        assert lost["kind"] == "NONE" and lost["askPerson"]
        await api.get("/chat/questions", CITIZEN, 403)
        waiting = (await api.get("/chat/questions", NODAL, search="zoo"))["items"]
        assert [q["text"] for q in waiting] == ["Is the zoo open on Mondays?"] and "askedBy" not in waiting[0]
        assert (await api.get("/dashboard/work", NODAL))["questions"]["count"] >= 1

        # they write it: hidden until published, then the assistant has it
        body = {"kind": "FAQ", "departmentCode": "GENERAL", "titleEn": "When is the zoo open?", "bodyEn": "Every day but Monday, 9 am to 5 pm.", "keywords": ["Zoo"], "answersQuestionId": waiting[0]["id"]}
        a = await api.post("/knowledge", body, NODAL, 201)
        assert not a["published"] and not a["translated"] and (await api.get("/chat/questions", NODAL, search="zoo"))["total"] == 0
        assert (await api.get("/knowledge", CITIZEN, search="zoo"))["total"] == 0 and (await ask("zoo timings?"))["kind"] == "NONE"
        await api.put(f"/knowledge/{a['id']}", {**body, "published": True}, NODAL)
        told = await ask("zoo timings?")
        assert told["articleId"] == a["id"] and "keywords" not in told["article"]

        # an answer that did not help comes back to the team too
        await api.post(f"/chat/{told['id']}/helpful", {"helpful": False}, CITIZEN)
        await api.post(f"/chat/{told['id']}/helpful", {"helpful": True}, ANITHA, 404)
        assert (await api.get("/chat/questions", NODAL, search="zoo timings"))["items"][0]["article"] == "When is the zoo open?"
        for user, yes in ((CITIZEN, True), (CITIZEN, False), (ANITHA, True)):
            await api.post(f"/knowledge/{a['id']}/helpful", {"helpful": yes}, user)
        seen = (await api.get("/knowledge", NODAL, search="zoo"))["items"][0]
        assert (seen["helpfulYes"], seen["helpfulNo"]) == (1, 1)

        # a department keeps its own articles, not another's
        assert "own departments" in (await api.post("/knowledge", {**body, "answersQuestionId": None}, HEALTH, 400))["detail"]
        assert "Another department" in (await api.put(f"/knowledge/{a['id']}", {**body, "departmentCode": "SANITATION"}, HEALTH, 400))["detail"]
        own = await api.post("/knowledge", {**body, "departmentCode": "SANITATION", "titleEn": "Bulky waste: whom to call", "answersQuestionId": None}, HEALTH, 201)
        assert own["mayChange"]
        assert "at least one paper" in (await api.post("/knowledge", {**body, "kind": "CHECKLIST", "answersQuestionId": None}, NODAL, 400))["detail"]
    run(steps)


def test_suggestions_and_ward_surveys(run):  # GRV-FR-027
    async def steps(api):
        # a suggestion goes to the department it concerns, and is answered with a reason
        no = await file(api, "Please suggest shaded benches at the station road bus stop.", categoryCode="SUGGESTION")
        waiting = (await api.get("/suggestions", NODAL, state="waiting"))["items"]
        assert no in [x["ticketNo"] for x in waiting] and (await api.get("/suggestions", EE, search=no))["total"] == 0
        assert (await api.get("/dashboard/work", NODAL))["suggestions"]["count"] >= 1
        sent = await api.post(f"/suggestions/{no}/send", {"departmentCode": "ENGINEERING"}, NODAL)
        assert sent["departmentCode"] == "ENGINEERING" and sent["categoryCode"] == "SUGGESTION" and sent["assignedTo"] == EE
        await api.post(f"/suggestions/{no}/reply", {"outcome": "ADOPTED", "text": "ok"}, EE, 422)
        said = await api.post(f"/suggestions/{no}/reply", {"outcome": "ADOPTED", "text": "Two benches with a roof go in by March."}, EE)
        assert said["reply"]["byName"] and said["status"] == "RESOLVED"
        await api.post(f"/suggestions/{no}/reply", {"outcome": "DECLINED", "text": "Changed our mind about it."}, EE, 400)
        mine = (await api.get("/suggestions", CITIZEN, search=no))["items"][0]
        assert mine["reply"]["outcome"] == "ADOPTED" and "byName" not in mine["reply"]
        assert (await api.get("/suggestions", NODAL, outcome="ADOPTED", search=no))["total"] == 1
        plain = await file(api, "Garbage lying at the corner of the vegetable market.")
        assert "not a suggestion" in (await api.post(f"/suggestions/{plain}/reply", {"outcome": "ADOPTED", "text": "We will take it up soon."}, NODAL, 400))["detail"]

        # a survey: written, opened, answered once a person, closed
        wards = {w["wardNumber"]: w["wardId"] for w in (await api.get("/me", NODAL))["wards"]}
        day = (datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)).date()
        faces = {"type": "FACES", "en": "How clean is your street?", "te": "మీ వీధి ఎంత శుభ్రంగా ఉంది?"}
        body = {"titleEn": "How is your ward?", "questions": [faces, {"type": "CHOICE", "en": "How often is garbage collected?", "options": [{"en": "Daily"}, {"en": "Less often"}]},
                                                                {"type": "TEXT", "en": "What should we fix first?"}],
                "wardIds": [wards[14], wards[22]], "targetPerWard": 6, "opensOn": str(day), "closesOn": str(day + datetime.timedelta(days=20))}
        await api.post("/surveys", body, HEALTH, 403)
        assert "smiley" in (await api.post("/surveys", {**body, "questions": body["questions"][1:]}, NODAL, 400))["detail"]
        s = await api.post("/surveys", body, NODAL, 201)
        sv = s["surveyNo"]
        assert s["state"] == "DRAFT" and sv not in [x["surveyNo"] for x in (await api.get("/surveys", CITIZEN))["items"]]
        good = {"wardId": wards[14], "answers": {"q1": "HAPPY", "q2": 0, "q3": "The drain by the school"}}
        assert "not open" in (await api.post(f"/surveys/{sv}/answers", good, CITIZEN, 400))["detail"]
        assert (await api.post(f"/surveys/{sv}/open", {}, NODAL))["state"] == "OPEN"
        await api.put(f"/surveys/{sv}", body, NODAL, 400)
        assert "face" in (await api.post(f"/surveys/{sv}/answers", {**good, "answers": {"q2": 0}}, CITIZEN, 400))["detail"]
        assert "not being held" in (await api.post(f"/surveys/{sv}/answers", {**good, "wardId": wards[35]}, CITIZEN, 400))["detail"]
        await api.post(f"/surveys/{sv}/answers", good, CITIZEN, 201)
        assert "already" in (await api.post(f"/surveys/{sv}/answers", good, CITIZEN, 409))["detail"]
        shown = next(x for x in (await api.get("/surveys", CITIZEN))["items"] if x["surveyNo"] == sv)
        assert shown["answered"] and "answers" not in shown

        # staff ask people at the door; too few answers in a ward show no score
        for i, face in enumerate(("HAPPY", "NEUTRAL", "UNHAPPY")):
            await api.post(f"/surveys/{sv}/answers", {"wardId": wards[14], "mobile": f"98480011{i:02d}", "answers": {"q1": face, "q2": 1}}, SANITARY, 201)
        await api.post(f"/surveys/{sv}/answers", {"wardId": wards[14], "mobile": "9848001100", "answers": {"q1": "HAPPY", "q2": 1}}, SANITARY, 409)
        r = await api.get(f"/surveys/{sv}/results", NODAL)
        assert r["answers"] == 4 and r["score"] is None and not r["results"] and all(w["score"] is None for w in r["wards"])
        await api.post(f"/surveys/{sv}/answers", {"wardId": wards[14], "mobile": "9848001109", "channel": "CALL", "answers": {"q1": "HAPPY", "q2": 1}}, CALL, 201)
        r = await api.get(f"/surveys/{sv}/results", COMMISSIONER)
        assert [(w["wardNumber"], w["answers"], w["score"]) for w in r["wards"]] == [(14, 5, 70), (22, 0, None)]
        assert [c["count"] for c in r["results"][0]["counts"]] == [3, 1, 1] and [c["count"] for c in r["results"][1]["counts"]] == [1, 4]
        said = await api.get(f"/surveys/{sv}/comments", NODAL)
        assert said["items"] == [{"text": "The drain by the school", "wardNumber": 14, "wardName": said["items"][0]["wardName"]}]
        assert (await api.post(f"/surveys/{sv}/close", {}, NODAL))["state"] == "CLOSED"
        await api.post(f"/surveys/{sv}/answers", {**good}, ANITHA, 400)
    run(steps)


def test_clusters_group_by_distance():
    from app.api.v1.grv.hotspots import Spot, clusters
    now = datetime.datetime(2026, 1, 1)
    spot = lambda i, north_m: Spot(str(i), "GARBAGE", now, 79.6, 18.0 + north_m / 111_320, None, None)  # noqa: E731
    row = [spot(i, m) for i, m in enumerate((0, 60, 120, 180, 5000, 5050, 5090))]
    assert [sorted(int(s.id) for s in g) for g in clusters(row, 130, 3)] == [[0, 1, 2, 3], [4, 5, 6]], "the busiest place takes its neighbours, once each"
    assert clusters(row, 130, 5) == [] and clusters([], 130, 2) == []


def test_hotspots_and_preventive_work(run):  # GRV-FR-028
    async def steps(api):
        async def mine(**q):
            return next((h for h in (await api.get("/hotspots", NODAL, limit=100, **q))["items"] if no_kind(h)), None)
        me = await api.get("/me", NODAL)
        kinds = {c["code"]: d for d in me["departments"] for c in d["categories"]}
        kind = "DRAIN_BLOCK"
        spot = {"categoryCode": kind, "latitude": AT["latitude"] + 0.02, "longitude": AT["longitude"] + 0.02, "wardId": next(w["wardId"] for w in me["wards"] if w["wardNumber"] == 14)}
        near = lambda i: {**spot, "latitude": spot["latitude"] + i * 0.0002}  # noqa: E731  about 22 m apart
        no_kind = lambda h: h["categoryCode"] == kind and abs(h["latitude"] - spot["latitude"]) < 0.002  # noqa: E731

        nos = [await file(api, f"Drain choked and spilling on the road, time {i}", **near(i)) for i in range(3)]
        await api.post("/hotspots/look", {}, HEALTH, 403)
        await api.post("/hotspots/look", {}, NODAL)
        assert await mine() is None, "three times is not yet a hotspot"
        nos.append(await file(api, "Drain choked and spilling again at the same corner", **near(3)))
        await api.post("/hotspots/look", {}, NODAL)
        h = await mine()
        assert h["complaints"] == 4 and h["status"] == "NEW" and h["order"] is None and h["mayAct"]
        assert (await api.post("/hotspots/look", {}, NODAL))["found"] == 0, "looking again finds nothing new"
        one = await api.get(f"/hotspots/{h['id']}", NODAL)
        assert {t["ticketNo"] for t in one["tickets"]} == set(nos)
        assert (await api.get("/dashboard/work", NODAL))["hotspots"]["count"] >= 1

        # its department orders the work; another department neither sees it nor acts on it
        dept = kinds[kind]["code"]
        officer, other = (EE, HEALTH) if dept == "ENGINEERING" else (HEALTH, EE)
        await api.get(f"/hotspots/{h['id']}", other, 404)
        soon = str(datetime.date.today() + datetime.timedelta(days=10))
        await api.post(f"/hotspots/{h['id']}/order", {"work": "short", "dueOn": soon}, NODAL, 422)
        await api.post(f"/hotspots/{h['id']}/order", {"work": "Desilt the drain and fix a grating", "dueOn": "2020-01-01"}, NODAL, 400)
        ordered = await api.post(f"/hotspots/{h['id']}/order", {"work": "Desilt the drain and fix a grating", "dueOn": soon}, NODAL, 201)
        assert ordered["status"] == "ORDERED" and ordered["order"]["orderNo"] and not ordered["order"]["late"] and ordered["order"]["givenToName"]
        await api.post(f"/hotspots/{h['id']}/dismiss", {"reason": "Not needed"}, NODAL, 400)

        # done; the complaints before it no longer count, and one after it shows the work did not hold
        done = await api.post(f"/hotspots/{h['id']}/done", {"note": "Desilted 40 m and fixed the grating"}, NODAL)
        assert done["status"] == "DONE" and done["complaintsAfter"] == 0 and done["worked"] is None
        await api.post("/hotspots/look", {}, NODAL)
        assert await mine() is None
        await file(api, "Drain is choked again after the repair work", **near(1))
        again = await mine(status="DONE")
        assert again["complaintsAfter"] == 1 and again["worked"] is False

        # set aside with a reason
        far = {**spot, "latitude": spot["latitude"] + 0.03}
        for i in range(4):
            await file(api, f"Drain overflowing beside the market gate {i}", **far)
        await api.post("/hotspots/look", {}, NODAL)
        second = next(x for x in (await api.get("/hotspots", NODAL, limit=100))["items"] if x["categoryCode"] == kind and abs(x["latitude"] - far["latitude"]) < 0.002)
        aside = await api.post(f"/hotspots/{second['id']}/dismiss", {"reason": "A burst pipe, already replaced"}, NODAL)
        assert aside["status"] == "DISMISSED" and aside["settledNote"]
        assert (await api.post("/hotspots/look", {}, NODAL))["found"] == 0
    run(steps)


def test_index_arithmetic():  # GRV-FR-030, by hand
    from collections import Counter
    from app.api.v1.grv.happiness import score
    w = {"transaction": 50, "quality": 25, "perception": 25}
    c = Counter(happy=6, neutral=2, unhappy=2, fixed=10, inTime=8, reopened=1, closed=10, confirmed=7, checked=4, passed=3)
    got = score(c, 60.0, w)  # net 40 -> 70; quality (70 + 90 + 80 + 75) / 4 = 78.75
    assert got["parts"]["transaction"] == 70 and got["parts"]["quality"] in (78.7, 78.8)
    assert abs(got["score"] - (70 * .5 + 78.75 * .25 + 60 * .25)) < 0.11
    alone = score(Counter(happy=1), None, w)
    assert alone["score"] == 100 and alone["parts"]["quality"] is None, "a part with nothing to go on is left out"
    assert score(Counter(), None, w)["score"] is None and score(c, 60.0, dict.fromkeys(w, 0))["score"] is None


def test_governance_and_happiness_index(run):  # GRV-FR-029, GRV-FR-030
    async def steps(api):
        # the one question after a payment: asked once, of the person who paid, about their own payment
        upin = next(x for x in (await api.get("/status/mine", CITIZEN, limit=100))["items"] if x["moduleCode"] == "PTX" and x["kind"] == "DUES")["number"]

        async def ptx(path, body):
            r = await api.c.post(G.replace("/grv", "/ptx") + path, headers=api.h(CITIZEN), json=body)
            assert r.status_code in (200, 201), r.text
            return r.json()
        order = await ptx("/payments/online/initiate", {"upin": upin, "amount": 100, "channel": "PORTAL"})
        paid = (await ptx("/payments/online/stub-gateway", {"orderId": order["orderId"], "outcome": "SUCCESS"}))["receipt"]["receiptNo"]
        asked = await api.get("/feedback/asks", CITIZEN, limit=100)
        assert any(x["reference"] == paid and x["kind"] == "PAYMENT" and x["moduleName"] for x in asked["items"])
        await api.post("/feedback", {"kind": "PAYMENT", "reference": paid, "level": "HAPPY"}, ANITHA, 404)
        before = await api.get("/happiness", COMMISSIONER)
        await api.post("/feedback", {"kind": "PAYMENT", "reference": paid, "level": "UNHAPPY", "comment": "The page was slow"}, CITIZEN, 201)
        await api.post("/feedback", {"kind": "PAYMENT", "reference": paid, "level": "HAPPY"}, CITIZEN, 409)
        assert not any(x["reference"] == paid for x in (await api.get("/feedback/asks", CITIZEN, limit=100))["items"])

        # and at the counter, by staff, with nothing about the person kept
        await api.post("/feedback/counter", {"moduleCode": "PTX", "level": "HAPPY"}, CSC, 201)
        await api.post("/feedback/counter", {"moduleCode": "NOPE", "level": "HAPPY"}, CSC, 400)
        await api.post("/feedback/counter", {"moduleCode": "PTX", "level": "HAPPY"}, CITIZEN, 403)

        # a complaint's answer counts too, and the index moves with all three
        no = await file(api, "Garbage heap burning beside the bus stop since morning")
        await fix(api, no)
        await api.post(f"/tickets/{no}/feedback", {"level": "UNHAPPY", "comment": "Only half was taken"}, CITIZEN)
        now = await api.get("/happiness", COMMISSIONER)
        assert now["answers"] == before["answers"] + 3 and now["levels"]["unhappy"] == before["levels"]["unhappy"] + 2
        assert 0 <= now["score"] <= 100 and now["trend"][-1]["score"] == now["score"] and now["running"]
        assert {t["touch"] for t in now["touches"] if t["answers"]} >= {"COMPLAINT", "PAYMENT", "COUNTER"}
        assert all(w["answers"] >= now["leastAnswers"] for w in now["wards"] + now["departments"] + now["services"])
        assert any(d["touch"] == "PAYMENT" and d["unhappy"] >= 1 for d in now["drivers"])
        await api.get("/happiness", HEALTH, 403)

        # down to the answer itself
        behind = await api.get("/happiness/answers", COMMISSIONER, level="UNHAPPY", limit=100)
        assert behind["total"] == now["levels"]["unhappy"] and {no, paid} <= {x["reference"] for x in behind["items"]}
        assert [x["reference"] for x in (await api.get("/happiness/answers", COMMISSIONER, search="page was slow"))["items"]] == [paid]
        mine = (await api.get("/happiness/answers", COMMISSIONER, departmentCode=(await api.get(f"/tickets/{no}", NODAL))["departmentCode"], level="UNHAPPY", limit=100))["items"]
        assert mine and all(x["touch"] == "COMPLAINT" and x["officerName"] for x in mine)
        assert all(x["reference"] is None for x in (await api.get("/happiness/answers", COMMISSIONER, touch="COUNTER"))["items"])

        # the weights are the city's to set
        rule = next(s for s in (await api.get("/settings", NODAL)) if s["key"] == "happiness")["value"]
        await api.put("/settings/happiness", {"value": {**rule, "transaction": 100, "quality": 0, "perception": 0}}, NODAL)
        only = await api.get("/happiness", COMMISSIONER)
        assert only["score"] == only["parts"]["transaction"] == round((only["net"] + 100) / 2, 1)
        await api.put("/settings/happiness", {"value": rule}, NODAL)

        # governance: six groups, and nothing made up for what is not connected
        g = await api.get("/governance", COMMISSIONER)
        assert [p["key"] for p in g["pillars"]] == ["responsiveness", "timeliness", "quality", "transparency", "participation", "outcomes"]
        every = {i["key"]: i for p in g["pillars"] for i in p["indicators"]}
        assert every["ack"]["value"] > 0 and every["days"]["value"] is not None and every["ptx"]["value"] is not None
        assert all(every[k]["state"] == "NOT_CONNECTED" and every[k]["value"] is None for k in ("social", "garbage", "swachhata"))
        assert all(0 <= i["value"] <= 100 for i in every.values() if i["unit"] == "%" and i["value"] is not None)
        await api.get("/governance", COMMISSIONER, 400, month="2999-01")
        for by in ("ward", "department", "service", "officer", "category", "channel"):
            rows = (await api.get("/governance/league", COMMISSIONER, by=by, limit=100))["items"]
            assert rows and [r["score"] for r in rows if r["score"] is not None] == sorted((r["score"] for r in rows if r["score"] is not None), reverse=True)
            assert all((r["place"] is None) == (r["fixed"] < 5) for r in rows), by

        # the committee's report is made once when a month ends, and stays as it was
        old = await file(api, "Garbage left by the school gate all last month")
        await backdate(old, created_at=datetime.datetime.utcnow() - datetime.timedelta(days=45))
        await api.post("/jobs/run", {}, NODAL)
        reports = await api.get("/governance/reports", COMMISSIONER)
        assert reports["total"] >= 1
        month = reports["items"][0]["month"]
        kept = await api.get(f"/governance/reports/{month}", NODAL)
        assert kept["mayPlace"] and len(kept["figures"]["pillars"]) == 6 and "score" in kept["figures"]["happiness"]
        assert (await api.post("/jobs/run", {}, NODAL))["committeeReports"] == 0
        today = str((datetime.datetime.utcnow() + datetime.timedelta(hours=5, minutes=30)).date())
        await api.post(f"/governance/reports/{month}/placed", {"placedOn": today}, COMMISSIONER, 403)
        await api.post(f"/governance/reports/{month}/placed", {"placedOn": "2020-01-01"}, NODAL, 400)
        done = await api.post(f"/governance/reports/{month}/placed", {"placedOn": today, "resolutionNo": "SC/112"}, NODAL)
        assert done["placedOn"] == today and done["placedByName"] and done["figures"] == kept["figures"] and not done["mayPlace"]
        await api.post(f"/governance/reports/{month}/placed", {"placedOn": today}, NODAL, 400)
    run(steps)
