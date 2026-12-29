"""
The City Map layer registry (SRS v2 4.2): every layer is declared once, with the module that owns it, who may see it, how it is
drawn and the function that supplies its features.

Adding a module's layers to the map is adding entries here: no new screen and no new endpoint. Modules that are not built yet
(streetlights, solid waste, parks, roads and the rest) are simply not listed, so the map shows nothing that is not real.
"""
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional

from . import providers as p
from .context import GisContext

PAID, DUE, ARREARS = "#3D8D51", "#D98A2B", "#B23A2E"
PAYMENT_COLOURS = {"PAID": PAID, "DUE": DUE, "ARREARS": ARREARS}
PAYMENT_LEGEND = [("Paid", PAID), ("Due this period", DUE), ("Arrears", ARREARS)]
COMPLAINT_COLOURS = {"OPEN": DUE, "OVERDUE": ARREARS, "CLOSED": "#80A0AF"}
# Trade Licences: a licence's state, an application's step, how sure the city is that a place trades unlicensed, and a ward's
# licensed share against the share the city counts as good (trl/oversight.py)
SUSPENDED, NONE = "#5C4A8F", "#94A3B8"
TRADE_COLOURS = {"IN_FORCE": PAID, "RENEW_DUE": DUE, "NOT_RENEWED": ARREARS, "SUSPENDED": SUSPENDED}
TRADE_LEGEND = [("Licence in force", PAID), ("Renewal due", DUE), ("Not renewed", ARREARS), ("Suspended", SUSPENDED)]
SUSPECT_COLOURS = {"LIKELY": ARREARS, "POSSIBLE": DUE}
APPLICATION_COLOURS = {"WITH_DESK": "#1565C0", "PAYMENT_DUE": DUE, "RETURNED": "#80A0AF"}
SHARE_COLOURS = {"GOOD": PAID, "FAIR": DUE, "LOW": ARREARS, "NONE": NONE}
ZONE_COLOURS = {"FREE": PAID, "RESTRICTED": DUE, "NONE": ARREARS}
SPOT_COLOURS = {"HELD": "#1565C0", "VACANT": NONE}
ACTION_COLOURS = {"WARNING": DUE, "FINE": ARREARS, "SEIZURE": SUSPENDED}
ROAD_COLOURS = {"NARROW": ARREARS, "MEDIUM": DUE, "WIDE": PAID, "UNKNOWN": NONE}
USE_COLOURS = {"RESIDENTIAL": "#E9C46A", "COMMERCIAL": "#1565C0", "MIXED": "#80A0AF", "INDUSTRIAL": SUSPENDED, "PUBLIC": "#2A9D8F", "GREEN": PAID}
OWED_COLOURS = {"HIGH": ARREARS, "MID": DUE, "LOW": "#E9C46A", "NONE": NONE}
# Fire NOC risk grades (the Fire NOC map's colours) and hydrants
FIRE_COLOURS = {"LOW": PAID, "MODERATE": DUE, "HIGH": "#C2571A", "SEVERE": ARREARS}
FIRE_LEGEND = [("Low risk", PAID), ("Moderate", DUE), ("High", "#C2571A"), ("Severe", ARREARS)]
HYDRANT = "#1565C0"
UNSAFE_COLOURS = {"NOTICE": DUE, "ORDERED": ARREARS, "SEALED": "#3B4A5A"}
HYDRANT_COLOURS = {"WORKING": HYDRANT, "NOT_WORKING": ARREARS, "UNKNOWN": NONE}
PERMIT_COLOURS = {"ASKED": DUE, "BUILDING": "#1565C0", "DONE": PAID}
RAIN_COLOURS = {"GOOD": "#1565C0", "CHECK": DUE, "STOPPED": ARREARS}
LOSS_COLOURS = {"GOOD": PAID, "NEAR": DUE, "HIGH": ARREARS, "NONE": NONE}
PARK_COLOURS = {"FREE": PAID, "BUSY": DUE, "FULL": ARREARS}
EVENT_COLOURS = {"ASKED": DUE, "AGREED": "#1565C0", "PERMITTED": PAID}
PLAN_COLOURS = {"WATER": "#1565C0", "NATURE": PAID, "HERITAGE": "#7A2E8E", "SAFETY": DUE, "ADS": NONE}
PLAN_GROUPS = [("Lakes, rivers and drains", "#1565C0"), ("Forest and nature", PAID), ("Monuments and heritage", "#7A2E8E"), ("Lines, airport and safety", DUE), ("No hoardings", NONE)]
LAYOUT_COLOURS = {"PLOT": "#E9C46A", "HELD": DUE, "OPEN": PAID, "ROAD": NONE}
HOARDING_COLOURS = {"LIVE": PAID, "SOON": DUE, "OVER": ARREARS, "FREE": NONE}
CASE_COLOURS = {"OPEN": "#1565C0", "LATE": ARREARS, "PERSON": "#80A0AF"}
FAULT_COLOURS = {"LEAK": DUE, "BURST": ARREARS, "ILLEGAL": "#7A2E8E"}

# who may see a layer
EVERYONE, STAFF, CITIZEN = "everyone", "staff", "citizen"


@dataclass(frozen=True)
class LayerDef:
    id: str
    title: str
    group: str
    module: str  # owner module code (PLT = the platform itself)
    geometry: str  # point, polygon
    audience: str
    permission: Optional[str]  # the owner module's permission key
    provider: Callable[[Any, GisContext], Awaitable[List[Dict]]]
    style: Dict[str, Any]
    legend: List[Dict[str, str]]
    description: str
    min_zoom: float = 0
    default_on: bool = True

    def visible_to(self, gctx: GisContext) -> bool:
        if self.audience == EVERYONE:
            return True
        if self.audience == CITIZEN:
            if self.module in ("PTX", "WTR"):  # a citizen's own properties come through either of the two
                return gctx.is_citizen and (gctx.ptx is not None or gctx.water is not None)
            return gctx.is_citizen and gctx.module_ctx(self.module) is not None
        return not gctx.is_citizen and self.module in gctx.modules and gctx.can(self.module, self.permission)

    def describe(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title, "group": self.group, "module": self.module, "geometry": self.geometry,
                "style": self.style, "legend": self.legend, "description": self.description, "minZoom": self.min_zoom,
                "defaultOn": self.default_on}


def _legend(items, shape: str) -> List[Dict[str, str]]:
    return [{"label": label, "color": colour, "shape": shape} for label, colour in items]


LAYERS: List[LayerDef] = [
    # ---- Boundaries (Town Planning, Module 13, will own these; until then the platform keeps them) ----
    LayerDef("zones", "Zones", "Boundaries", "PLT", "polygon", EVERYONE, None, p.zones,
             {"type": "line", "color": "#6B4FA0", "width": 2.5, "dash": [3, 2]}, _legend([("Zone boundary", "#6B4FA0")], "line"),
             "Administrative zones of the city", default_on=False),
    LayerDef("wards", "Wards", "Boundaries", "PLT", "polygon", EVERYONE, None, p.wards,
             {"type": "fill", "color": "#0B2A5B", "opacity": 0.04, "outline": "#0B2A5B", "width": 1.6, "labels": True},
             _legend([("Ward boundary", "#0B2A5B")], "line"), "Ward boundaries with their numbers and names"),
    LayerDef("localities", "Localities", "Boundaries", "PLT", "polygon", EVERYONE, None, p.localities,
             {"type": "line", "color": "#1F8A8A", "width": 1.2, "dash": [2, 2]}, _legend([("Locality", "#1F8A8A")], "line"),
             "Colonies and localities inside each ward", min_zoom=13, default_on=False),

    # ---- Property Tax (Module 1) ----
    LayerDef("ptx-parcels", "Land parcels", "Property Tax", "PTX", "polygon", STAFF, "gis.view", p.ptx_parcels,
             {"type": "fill", "by": "paymentStatus", "colors": PAYMENT_COLOURS, "opacity": 0.45, "outline": "#ffffff", "width": 1},
             _legend(PAYMENT_LEGEND, "fill"), "Every assessed property's plot, coloured by tax payment", min_zoom=15),
    LayerDef("ptx-properties", "Properties by payment", "Property Tax", "PTX", "point", STAFF, "gis.view", p.ptx_properties,
             {"type": "circle", "icon": "house", "by": "paymentStatus", "colors": PAYMENT_COLOURS, "radius": 6, "outline": "#ffffff",
              "cluster": "#3D8D51"},
             _legend(PAYMENT_LEGEND, "circle"), "Assessed properties, coloured by tax payment"),
    LayerDef("ptx-footprints", "Buildings", "Property Tax", "PTX", "polygon", STAFF, "gis.view", p.ptx_footprints,
             {"type": "extrusion", "by": "state", "colors": {"ASSESSED": "#8AA1B8", "UNASSESSED": ARREARS, "MISMATCH": DUE},
              "height": "heightM", "opacity": 0.8},
             _legend([("Assessed", "#8AA1B8"), ("Not on the tax roll", ARREARS), ("Bigger than on record", DUE)], "fill"),
             "Building footprints from the base map; raised by floors in 3D", min_zoom=15, default_on=False),
    LayerDef("ptx-unassessed", "Buildings not on the tax roll", "Property Tax", "PTX", "point", STAFF, "gis.view", p.ptx_unassessed,
             {"type": "circle", "icon": "square", "color": ARREARS, "radius": 7, "outline": "#ffffff", "ring": True},
             _legend([("No property number yet", ARREARS)], "circle"), "Buildings on the map that have no UPIN (PT-50)",
             default_on=False),
    LayerDef("ptx-mismatch", "Bigger on the map than on record", "Property Tax", "PTX", "point", STAFF, "gis.view", p.ptx_mismatch,
             {"type": "circle", "icon": "square", "color": DUE, "radius": 7, "outline": "#ffffff", "ring": True},
             _legend([("Area larger than assessed", DUE)], "circle"), "Assessed buildings whose mapped area is larger (PT-51)",
             default_on=False),

    # ---- Water & Sewerage (Module 2) ----
    LayerDef("wtr-connections", "Water connections", "Water & Sewerage", "WTR", "point", STAFF, "connection.view", p.wtr_connections,
             {"type": "circle", "icon": "drop", "by": "paymentStatus", "colors": PAYMENT_COLOURS, "radius": 5, "outline": "#1565C0", "width": 2,
              "cluster": "#1565C0"},
             _legend([("Paid", PAID), ("Bill due", DUE), ("Arrears", ARREARS)], "circle"),
             "Every water connection, coloured by bill payment (WB-60)"),
    LayerDef("wtr-complaints", "Water complaints", "Water & Sewerage", "WTR", "point", STAFF, "connection.view", p.wtr_complaints,
             {"type": "circle", "icon": "alert", "pulse": "OVERDUE", "by": "state", "colors": COMPLAINT_COLOURS, "radius": 6, "outline": "#ffffff",
              "ring": True, "cluster": "#B23A2E"},
             _legend([("Open", DUE), ("Past its deadline", ARREARS), ("Closed recently", "#80A0AF")], "circle"),
             "Open complaints and those closed in the last 90 days (WB-61)"),
    LayerDef("wtr-illegal", "Illegal connection cases", "Water & Sewerage", "WTR", "point", STAFF, "connection.view", p.wtr_illegal,
             {"type": "circle", "icon": "flag", "color": "#7A2E8E", "radius": 6, "outline": "#ffffff", "ring": True},
             _legend([("Reported case", "#7A2E8E")], "circle"), "Reported illegal connections and their status", default_on=False),
    LayerDef("wtr-dmas", "Water losses by DMA", "Water & Sewerage", "WTR", "polygon", STAFF, "network.view", p.wtr_dmas,
             {"type": "fill", "by": "band", "colors": LOSS_COLOURS, "opacity": 0.22, "outline": "#1565C0", "width": 1.6, "labels": True},
             _legend([("Within the limit", PAID), ("Close to it", DUE), ("Above it", ARREARS), ("Not known", NONE)], "fill"),
             "District metered areas by the water they lost in their latest month", default_on=False),
    LayerDef("wtr-pipes", "Water pipes", "Water & Sewerage", "WTR", "polygon", STAFF, "network.view", p.wtr_pipes,
             {"type": "line", "by": "status", "colors": {"WORKING": "#1565C0", "NOT_WORKING": ARREARS}, "width": 3},
             _legend([("In use", "#1565C0"), ("Not working", ARREARS)], "line"), "The mains and distribution pipes on the network register", default_on=False),
    LayerDef("wtr-assets", "Valves, meters and sampling points", "Water & Sewerage", "WTR", "point", STAFF, "network.view", p.wtr_assets,
             {"type": "circle", "dot": True, "by": "status", "colors": {"WORKING": "#1565C0", "NOT_WORKING": ARREARS}, "radius": 6, "outline": "#ffffff"},
             _legend([("Working", "#1565C0"), ("Not working", ARREARS)], "circle"), "What stands on the pipes, with reservoirs, filling points and treatment plants", default_on=False),
    LayerDef("wtr-faults", "Leaks and illegal connections", "Water & Sewerage", "WTR", "point", STAFF, "losses.view", p.wtr_faults,
             {"type": "circle", "icon": "alert", "by": "kind", "colors": FAULT_COLOURS, "radius": 6, "outline": "#ffffff", "ring": True},
             _legend([("Leak", DUE), ("Burst", ARREARS), ("Illegal connection", "#7A2E8E")], "circle"), "Those still open, marked on the network", default_on=False),

    # ---- Trade Licences (Module 5) ----
    LayerDef("trl-ward-share", "Licensed share by ward", "Trade Licences", "TRL", "polygon", STAFF, "map.view", p.trl_ward_share,
             {"type": "fill", "by": "band", "colors": SHARE_COLOURS, "opacity": 0.3, "outline": "#ffffff", "width": 1.2},
             _legend([("At or above the city's target", PAID), ("Close to it", DUE), ("Well below it", ARREARS), ("No trades known", NONE)],
                     "fill"),
             "Each ward shaded by the share of its known trades that hold a licence in force, as on the Reports page", default_on=False),
    LayerDef("trl-trades", "Licensed trades", "Trade Licences", "TRL", "point", STAFF, "map.view", p.trl_trades,
             {"type": "circle", "icon": "shop", "by": "state", "colors": TRADE_COLOURS, "radius": 6, "outline": "#ffffff", "cluster": "#3D8D51"},
             _legend(TRADE_LEGEND, "circle"), "Every licensed trade, coloured by its licence: in force, due for renewal, not renewed or suspended"),
    LayerDef("trl-suspects", "May be trading without a licence", "Trade Licences", "TRL", "point", STAFF, "map.view", p.trl_suspects,
             {"type": "circle", "icon": "flag", "by": "level", "colors": SUSPECT_COLOURS, "radius": 6, "outline": "#ffffff", "ring": True,
              "cluster": "#B23A2E"},
             _legend([("Several records agree", ARREARS), ("One record so far", DUE)], "circle"),
             "Places other records say are trading without a licence, still being followed up", default_on=False),
    LayerDef("trl-lapsed", "Licences not renewed", "Trade Licences", "TRL", "point", STAFF, "map.view", p.trl_lapsed,
             {"type": "circle", "icon": "shop", "color": ARREARS, "radius": 6, "outline": "#ffffff", "cluster": "#B23A2E"},
             _legend([("Not renewed", ARREARS)], "circle"), "Trades whose licence ended and was not renewed", default_on=False),
    LayerDef("trl-lost-fees", "Unpaid fees by ward", "Trade Licences", "TRL", "polygon", STAFF, "map.view", p.trl_lost_fees,
             {"type": "fill", "by": "band", "colors": OWED_COLOURS, "opacity": 0.3, "outline": "#ffffff", "width": 1.2},
             _legend([("Most unpaid", ARREARS), ("A middle share", DUE), ("Least unpaid", "#E9C46A"), ("Nothing unpaid", NONE)], "fill"),
             "Each ward shaded by the licence fees not renewed, with late fees, against the ward that owes most", default_on=False),
    LayerDef("city-landuse", "Land use (master plan)", "City layers", "TRL", "polygon", STAFF, "map.view", p.city_landuse,
             {"type": "fill", "by": "use", "colors": USE_COLOURS, "opacity": 0.28, "width": 1, "dashApproximate": True},
             _legend([("Residential", "#E9C46A"), ("Commercial", "#1565C0"), ("Mixed use", "#80A0AF"), ("Industrial", SUSPENDED),
                      ("Public", "#2A9D8F"), ("Green", PAID)], "fill"),
             "What the master plan keeps each area for; a dashed outline is only approximate", default_on=False),
    LayerDef("city-roads", "Roads and widths", "City layers", "TRL", "polygon", STAFF, "map.view", p.city_roads,
             {"type": "line", "by": "band", "colors": ROAD_COLOURS, "width": 4, "dashApproximate": True},
             _legend([("Up to 20 ft", ARREARS), ("Up to 30 ft", DUE), ("Over 30 ft", PAID), ("Width not known", NONE)], "line"),
             "Each road by the width band its trades are charged on; a dashed road is only approximate", default_on=False),
    LayerDef("city-places", "Schools, hospitals and other public places", "City layers", "TRL", "point", STAFF, "map.view", p.city_places,
             {"type": "circle", "dot": True, "color": "#5C4A8F", "radius": 6, "outline": "#ffffff"},
             _legend([("School, hospital, market, park or place of worship", "#5C4A8F")], "circle"), "Used by the distance rules of Trade Licences and by Town Planning's ward analysis",
             default_on=False),
    LayerDef("trl-vend-zones", "Vending zones", "Street vending", "TRL", "polygon", STAFF, "vending.view", p.trl_vend_zones,
             {"type": "fill", "by": "kind", "colors": ZONE_COLOURS, "opacity": 0.22, "width": 2, "dashApproximate": True},
             _legend([("Free to vend", PAID), ("Restricted", DUE), ("No vending", ARREARS)], "fill"),
             "The zones the Town Vending Committee set; a dashed outline is only approximate", default_on=False),
    LayerDef("trl-vend-spots", "Vending spots", "Street vending", "TRL", "point", STAFF, "vending.view", p.trl_vend_spots,
             {"type": "circle", "dot": True, "by": "state", "colors": SPOT_COLOURS, "radius": 5, "outline": "#ffffff"},
             _legend([("Held by a certified vendor", "#1565C0"), ("Vacant", NONE)], "circle"),
             "Each numbered spot and whether a vendor holds it", default_on=False, min_zoom=15),
    LayerDef("trl-vend-units", "Food trucks and night markets", "Street vending", "TRL", "point", STAFF, "vending.view", p.trl_vend_units,
             {"type": "circle", "icon": "shop", "color": "#1565C0", "radius": 6, "outline": "#ffffff"},
             _legend([("Licensed place", "#1565C0")], "circle"), "Where each is licensed to stand, with its hours", default_on=False),
    LayerDef("trl-vend-actions", "Warnings, fines and seizures", "Street vending", "TRL", "point", STAFF, "vending.view", p.trl_vend_actions,
             {"type": "circle", "icon": "alert", "by": "kind", "colors": ACTION_COLOURS, "radius": 6, "outline": "#ffffff"},
             _legend([("Warning", DUE), ("Fine", ARREARS), ("Goods seized", SUSPENDED)], "circle"),
             "What was recorded in the street over the last ninety days", default_on=False),
    LayerDef("trl-applications", "Applications in progress", "Trade Licences", "TRL", "point", STAFF, "map.view", p.trl_applications,
             {"type": "circle", "icon": "file", "by": "status", "colors": APPLICATION_COLOURS, "radius": 6, "outline": "#ffffff"},
             _legend([("With the licensing desk", "#1565C0"), ("Waiting for payment", DUE), ("Returned to the trader", "#80A0AF")], "circle"),
             "Applications for a licence, a change or a move that are not decided yet", default_on=False),

    LayerDef("uch-parking", "Parking places", "Parking and public places", "UCH", "polygon", EVERYONE, None, p.uch_parking,
             {"type": "fill", "by": "state", "colors": PARK_COLOURS, "opacity": 0.55, "outline": "#0B2A5B", "width": 4, "radius": 7, "labels": True},
             _legend([("Bays free", PAID), ("Nearly full", DUE), ("Full", ARREARS)], "fill"), "Bays on roads, lots and grounds, with how many are free now", default_on=False),
    LayerDef("uch-spaces", "Parks, grounds and halls to book", "Parking and public places", "UCH", "point", EVERYONE, None, p.uch_spaces,
             {"type": "circle", "icon": "plant", "by": "state", "colors": {"FREE": PAID, "IN_USE": DUE}, "radius": 7, "outline": "#ffffff"},
             _legend([("Free now", PAID), ("In use now", DUE)], "circle"), "Places the city lets for functions and meetings", default_on=False),
    LayerDef("uch-events", "Processions, pandals and rallies", "Parking and public places", "UCH", "polygon", STAFF, "events.view", p.uch_events,
             {"type": "fill", "by": "state", "colors": EVENT_COLOURS, "opacity": 0.5, "outline": "#0B2A5B", "width": 5, "radius": 7, "labels": True},
             _legend([("Asked for", DUE), ("Agreed, to be paid", "#1565C0"), ("Permitted", PAID)], "fill"), "Permits to use a road that are asked for or still to come", default_on=False),
    LayerDef("uch-fines", "Spot fines for waste", "Parking and public places", "UCH", "point", STAFF, "fines.view", p.uch_fines,
             {"type": "circle", "icon": "alert", "by": "state", "colors": {"DUE": ARREARS, "PAID": "#80A0AF"}, "radius": 6, "outline": "#ffffff"},
             _legend([("Not paid", ARREARS), ("Paid", "#80A0AF")], "circle"), "Where fines were issued over the last ninety days", default_on=False),

    LayerDef("tpl-areas", "Protected areas", "Town planning", "TPL", "polygon", EVERYONE, None, p.tpl_areas,
             {"type": "fill", "by": "group", "colors": PLAN_COLOURS, "opacity": 0.4, "outline": "#0B2A5B", "width": 3, "radius": 6, "labels": True},
             _legend(PLAN_GROUPS, "fill"), "Lakes, drains, monuments, railway and power lines that limit building near them", default_on=False),
    LayerDef("tpl-widening", "Roads to be widened", "Town planning", "TPL", "polygon", EVERYONE, None, p.tpl_widening,
             {"type": "fill", "color": ARREARS, "opacity": 0.35, "outline": ARREARS, "width": 1.5, "labels": True},
             _legend([("Land the road will take", ARREARS)], "fill"), "Roads at the width the master plan gives them", default_on=False),
    LayerDef("tpl-cases", "Planning applications", "Town planning", "TPL", "point", STAFF, "cases.view", p.tpl_cases,
             {"type": "circle", "icon": "file", "by": "state", "colors": CASE_COLOURS, "radius": 6, "outline": "#ffffff"},
             _legend([("In time", "#1565C0"), ("Late", ARREARS), ("Waits for the applicant", "#80A0AF")], "circle"), "Applications to the town planning section that are not decided yet", default_on=False),
    LayerDef("tpl-layouts", "Plots of approved layouts", "Town planning", "TPL", "polygon", EVERYONE, None, p.tpl_layouts,
             {"type": "fill", "by": "state", "colors": LAYOUT_COLOURS, "opacity": 0.45, "outline": "#0B2A5B", "width": 1, "labels": True},
             _legend([("Plot", "#E9C46A"), ("Held by the city as security", DUE), ("Open space or amenity", PAID), ("Road", NONE)], "fill"), "Every plot of a layout the city approved; one held as security cannot be sold yet", min_zoom=14, default_on=False),
    LayerDef("tpl-violations", "Unpermitted buildings and encroachments", "Town planning", "TPL", "point", STAFF, "cases.view", p.tpl_violations,
             {"type": "circle", "icon": "flag", "by": "state", "colors": CASE_COLOURS, "radius": 6, "outline": "#ffffff", "ring": True},
             _legend([("In time", "#1565C0"), ("Late", ARREARS), ("Waits for the owner", "#80A0AF")], "circle"), "Enforcement cases that are not finished", default_on=False),
    LayerDef("tpl-hoardings", "Hoardings", "Town planning", "TPL", "point", STAFF, "cases.view", p.tpl_hoardings,
             {"type": "circle", "icon": "square", "by": "state", "colors": HOARDING_COLOURS, "radius": 6, "outline": "#ffffff"},
             _legend([("Permitted", PAID), ("Ends within a month", DUE), ("Run out", ARREARS), ("Free site of the city", NONE)], "circle"), "Hoardings with a permission, those whose permission ran out, and the city's free sites", default_on=False),

    # ---- The citizen's own places ----
    LayerDef("my-properties", "My properties", "My places", "PTX", "polygon", CITIZEN, None, p.my_properties,
             {"type": "fill", "by": "paymentStatus", "colors": PAYMENT_COLOURS, "opacity": 0.5, "outline": "#0B2A5B", "width": 2.5,
              "radius": 8, "labels": True},
             _legend([("Tax paid", PAID), ("Tax due", DUE), ("Tax arrears", ARREARS)], "fill"),
             "Properties under your Property Tax account"),
    LayerDef("my-connections", "My water connections", "My places", "WTR", "point", CITIZEN, None, p.my_connections,
             {"type": "circle", "icon": "drop", "by": "paymentStatus", "colors": PAYMENT_COLOURS, "radius": 7, "outline": "#1565C0", "width": 2.5},
             _legend([("Bill paid", PAID), ("Bill due", DUE), ("Bill overdue", ARREARS)], "circle"),
             "Water connections on your properties"),
    LayerDef("my-complaints", "My complaints", "My places", "WTR", "point", CITIZEN, None, p.my_complaints,
             {"type": "circle", "icon": "alert", "pulse": "OVERDUE", "by": "state", "colors": COMPLAINT_COLOURS, "radius": 6, "outline": "#ffffff",
              "ring": True},
             _legend([("Being worked on", DUE), ("Past its deadline", ARREARS), ("Closed", "#80A0AF")], "circle"),
             "Complaints you raised about your connections"),
    LayerDef("fnc-buildings", "Fire NOC buildings by risk", "Fire NOC", "FNC", "point", STAFF, None, p.fnc_buildings,
             {"type": "circle", "icon": "alert", "by": "grade", "colors": FIRE_COLOURS, "radius": 6, "outline": "#ffffff", "cluster": "#B23A2E"},
             _legend(FIRE_LEGEND, "circle"), "Buildings with a Fire NOC or an application, coloured by fire risk grade"),
    LayerDef("fnc-unsafe", "Buildings under fire notice", "Fire NOC", "FNC", "point", STAFF, None, p.fnc_unsafe,
             {"type": "circle", "icon": "alert", "by": "state", "colors": UNSAFE_COLOURS, "radius": 7, "outline": "#ffffff", "ring": True, "cluster": ARREARS},
             _legend([("Notice given", DUE), ("Ordered closed", ARREARS), ("Closed and sealed", "#3B4A5A")], "circle"), "Buildings the fire cell is acting on, by how far it has gone"),
    LayerDef("fnc-stations", "Fire stations", "Fire NOC", "FNC", "point", STAFF, None, p.fnc_stations,
             {"type": "circle", "icon": "building", "color": "#0E3A52", "radius": 7, "outline": "#ffffff"},
             _legend([("Fire station", "#0E3A52")], "circle"), "Where the fire engines come from", default_on=False),
    LayerDef("fnc-hydrants", "Fire hydrants", "Fire NOC", "FNC", "point", STAFF, None, p.fnc_hydrants,
             {"type": "circle", "icon": "drop", "by": "status", "colors": HYDRANT_COLOURS, "radius": 5, "outline": "#ffffff", "cluster": HYDRANT},
             _legend([("Working", HYDRANT), ("Not working", ARREARS), ("Not on the water network yet", NONE)], "circle"), "The city's fire hydrants, from Water's network (I-39)",
             default_on=False),
    LayerDef("bpm-permits", "Building permits", "Building Permissions", "BPM", "point", STAFF, None, p.bpm_permits,
             {"type": "circle", "icon": "building", "by": "stage", "colors": PERMIT_COLOURS, "radius": 6, "outline": "#ffffff", "cluster": "#1565C0"},
             _legend([("Being decided", DUE), ("Allowed, or being built", "#1565C0"), ("Finished, with its certificate", PAID)], "circle"), "Applications and permits for buildings, by how far they are"),
    LayerDef("bpm-rain", "Rainwater structures", "Building Permissions", "BPM", "point", STAFF, None, p.bpm_rain,
             {"type": "circle", "icon": "drop", "by": "state", "colors": RAIN_COLOURS, "radius": 5, "outline": "#ffffff", "cluster": "#1565C0"},
             _legend([("Certified", "#1565C0"), ("To be checked before the monsoon", DUE), ("Not working, or run out", ARREARS)], "circle"),
             "Pits, shafts and tanks that put rain into the ground, with the water each is expected to give back in a year", default_on=False),
    LayerDef("my-licences", "My trade licences", "My places", "TRL", "point", CITIZEN, None, p.my_licences,
             {"type": "circle", "icon": "shop", "by": "state", "colors": TRADE_COLOURS, "radius": 7, "outline": "#0B2A5B", "width": 2.5},
             _legend(TRADE_LEGEND, "circle"), "Trades under your trade licence account"),
]

BY_ID: Dict[str, LayerDef] = {layer.id: layer for layer in LAYERS}


def visible_layers(gctx: GisContext) -> List[LayerDef]:
    return [layer for layer in LAYERS if layer.visible_to(gctx)]


# Quick views: one tap sets the layers for a job. A view lists only layers the user may see, and is offered only when it has
# something of its own to show (beyond the ward boundaries).
VIEWS = [
    ("tax", "Tax collection", "ri-government-line", ["wards", "ptx-parcels", "ptx-properties"]),
    ("water", "Water network", "ri-drop-line", ["wards", "wtr-dmas", "wtr-pipes", "wtr-assets", "wtr-faults"]),
    ("water-bills", "Water connections", "ri-drop-line", ["wards", "wtr-connections", "wtr-complaints"]),
    ("issues", "Complaints", "ri-alarm-warning-line", ["wards", "wtr-complaints", "wtr-illegal", "ptx-unassessed", "ptx-mismatch"]),
    ("buildings", "Buildings", "ri-building-2-line", ["wards", "ptx-footprints", "ptx-unassessed", "ptx-mismatch"]),
    ("licences", "Trade licences", "ri-store-2-line", ["wards", "trl-ward-share", "trl-trades", "trl-suspects"]),
    ("siting", "Roads and land use", "ri-road-map-line", ["wards", "city-landuse", "city-roads", "city-places"]),
    ("vending", "Street vending", "ri-store-3-line", ["wards", "trl-vend-zones", "trl-vend-spots", "trl-vend-units"]),
    ("gaps", "Unlicensed and expired", "ri-alarm-warning-line", ["wards", "trl-lost-fees", "trl-lapsed", "trl-suspects"]),
    ("public", "Parking and events", "ri-parking-box-line", ["wards", "uch-parking", "uch-spaces", "uch-events"]),
    ("planning", "Town planning", "ri-map-2-line", ["wards", "city-landuse", "city-roads", "tpl-areas", "tpl-widening", "tpl-layouts", "tpl-cases", "tpl-violations", "tpl-hoardings"]),
    ("permits", "Building permits", "ri-building-4-line", ["wards", "city-landuse", "bpm-permits", "bpm-rain"]),
    ("fire", "Fire risk", "ri-fire-line", ["wards", "fnc-buildings", "fnc-unsafe", "fnc-stations", "fnc-hydrants"]),
]


def visible_views(gctx: GisContext) -> List[Dict[str, Any]]:
    if gctx.is_citizen:
        return []
    mine = {layer.id for layer in visible_layers(gctx)}
    out = []
    for vid, title, icon, ids in VIEWS:
        layers = [i for i in ids if i in mine]
        if any(i not in ("wards", "zones", "localities") for i in layers):
            out.append({"id": vid, "title": title, "icon": icon, "layers": layers})
    if len(out) > 1:
        out.append({"id": "everything", "title": "Everything", "icon": "ri-stack-line", "layers": sorted(mine - {"zones", "localities"})})
    return out
