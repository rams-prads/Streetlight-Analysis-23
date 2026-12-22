"""
Module 3 (GRV) - Citizen Service Desk & Grievance API, mounted at /api/v1/grv.

This first slice covers the grievance core: intake from every channel, contact check, classification and routing, ward from
location, repeats, priority and VIP references, time limits, assignment, field resolution with photo proof, transfer, extra
time, reopening, escalation, quality checks, citizen ratings and the dashboard (GRV-G01..G03, G06..G17, G26). RTI, the
WhatsApp assistant, state platforms, the call-centre console and broadcasts follow later. SMS, WhatsApp and e-mail go
through a stand-in sender that logs each message.
"""
from fastapi import APIRouter

from . import admin, assets, dashboard, governance, guarantee, handoff, happiness, hotspots, knowledge, petitions, quality, referrals, rti, rti_inputs, rti_penalties, rti_returns, rti_third_party, status, suggestions, surveys, taxonomy, tickets

router = APIRouter(prefix="/grv")
router.include_router(admin.router, tags=["Grievance - Access, code lists and settings"])
router.include_router(assets.router, tags=["Grievance - Things with QR codes"])
router.include_router(taxonomy.router, tags=["Grievance - Kinds of complaint and their rules"])
router.include_router(dashboard.router, tags=["Grievance - Dashboard"])
router.include_router(tickets.router, tags=["Grievance - Complaints"])
router.include_router(handoff.router, tags=["Grievance - Complaints handed to other modules"])
router.include_router(petitions.router, tags=["Grievance - Petitions and grievance days"])
router.include_router(referrals.router, tags=["Grievance - Referrals from representatives"])
router.include_router(quality.router, tags=["Grievance - Quality checks"])
router.include_router(status.router, tags=["Grievance - Status queries"])
router.include_router(knowledge.router, tags=["Grievance - Knowledge base and assistant"])
router.include_router(governance.router, tags=["Grievance - Good governance"])
router.include_router(happiness.router, tags=["Grievance - Happiness index"])
router.include_router(hotspots.router, tags=["Grievance - Hotspots"])
router.include_router(suggestions.router, tags=["Grievance - Suggestions"])
router.include_router(surveys.router, tags=["Grievance - Perception surveys"])
router.include_router(guarantee.router, tags=["Grievance - Services guarantee"])
router.include_router(rti_third_party.router, tags=["Grievance - RTI third parties"])
router.include_router(rti_inputs.router, tags=["Grievance - RTI department inputs"])
router.include_router(rti_penalties.router, tags=["Grievance - RTI penalties"])
router.include_router(rti_returns.router, tags=["Grievance - RTI returns"])
router.include_router(rti.router, tags=["Grievance - Right to Information"])
