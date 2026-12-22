"""
Module 2 (WTR) - Water & Utility Billing API, mounted at /api/v1/water.

The module reads the platform's tenant, ward and zone code lists. Two links to other modules are live: the citizen's property link
(property_link.py), a citizen's Property Tax properties and the water connections on them; and Grievance, which hands over the
complaints that are Water's and hears how they go (calls.py). The other planned links are defined
in settings 'integrationLinks' and are off (SRS 3.7).
"""
from fastapi import APIRouter

from . import admin, applications, approvals, arrears, billing, calls, complaints, connections, incidents, meters, payments, property_link, reports

router = APIRouter(prefix="/water")
router.include_router(connections.router, tags=["Water - Connections"])
router.include_router(applications.router, tags=["Water - Applications"])
router.include_router(meters.router, tags=["Water - Meters & Readings"])
router.include_router(billing.router, tags=["Water - Tariffs & Billing"])
router.include_router(payments.router, tags=["Water - Collection"])
router.include_router(arrears.router, tags=["Water - Arrears & Disconnection"])
router.include_router(approvals.router, tags=["Water - Approvals"])
router.include_router(complaints.router, tags=["Water - Complaints & Illegal Connections"])
router.include_router(calls.router, tags=["Water - Call for service"])
router.include_router(incidents.router, tags=["Water - Area incidents"])
router.include_router(reports.router, tags=["Water - Reports & GIS"])
router.include_router(admin.router, tags=["Water - Administration & Integration"])
router.include_router(property_link.router, tags=["Water - Property Tax link"])
