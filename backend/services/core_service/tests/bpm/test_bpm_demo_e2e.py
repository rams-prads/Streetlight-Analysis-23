"""The sample drawing and drone survey a new, empty database gets (SRS BPM-FR-005, 013): they load, and they show each kind of answer."""
import os

os.environ["TPL_DEMO"] = "1"
from bpm_kit import *  # noqa: E402,F401,F403
from bpm_kit import B, PLANNER  # noqa: E402


def test_the_sample_drawing_and_survey(run):
    async def steps(api):
        a = (await api.get("/applications", PLANNER, base=B, search="Little Angels School"))["items"][0]
        full = await api.get(f"/applications/{a['appNo']}", PLANNER, base=B)
        d = full["drawings"][0]
        assert (d["measured"]["groundCoverSqm"], d["measured"]["builtUpSqm"], d["measured"]["plotSqm"], d["measured"]["heightM"], d["measured"]["parkingSlots"]) == (1500, 6000, 3200, 14, 95)
        assert [d["measured"][k] for k in ("setbackFrontM", "setbackRearM", "setbackSideM")] == [5, 3, 3] and [r["en"] for r in full["scrutiny"] if not r["ok"]] == []
        assert {"DRAWN-STAIR", "DRAWN-SOLAR", "DRAWN-EV", "DRAWN-BAY"} <= {r["code"] for r in full["scrutiny"]}
        f = await api.c.get(f"{B}/drawings/{d['id']}/file", headers=await api._head(PLANNER))
        assert f.status_code == 200 and b"FLOOR_1_TO_3" in f.content

        s = (await api.get("/surveys", PLANNER, base=B))["items"][0]
        assert s["outlines"] == 7 and s["counts"] == {"OK": 1, "OVER": 1, "BEYOND": 1, "EARLY": 1, "NO_PERMIT": 3} and s["waiting"] == 5
        got = {x["name"]: x for x in (await api.get("/survey-finds", PLANNER, base=B))["items"]}
        assert got["Shed on the bypass"]["answer"] == "LEFT" and got["Prasad Clinic"]["state"] == "EARLY" and "Bhadrakali" in got["Two floors by the lake"]["limits"][0]["name"]
    run(steps)
