"""
The first set of building rules a city starts with (SRS TPL-FR-002, 019, 023). Only the shape of it is fixed: every value is data, changed by proposing a
new set with its own date. The tables of heights, gaps and cover are the samples Building Permissions already used, so joining the two changes no answer.
`status` says how sure a value is: KNOWN (in the law or the state's rules) or SAMPLE (the city has to give its own).

A use in a zone is YES, ASK (allowed if the planning officer agrees) or NO.
A protected kind says how far its limit reaches, by nothing (`m`), by its size, its width, its voltage or its grade (`by` and `limits`), what happens inside
that limit (`effect`: NO building, NOC of its authority, HEIGHT, or NOTE), and, for a monument, a second ring further out.
"""
from typing import Any, Dict

NO, ASK, YES = "NO", "ASK", "YES"

DEFAULT_RULES: Dict[str, Any] = {
    "isSample": True,
    "source": "Heights, gaps and cover simplified from G.O.Ms.No.168 (2012); the city enters its own tables",
    "highRiseM": 18,
    "zones": [
        {"code": "R", "name": "Residential", "nameTe": "నివాస ప్రాంతం", "landUses": ["RESIDENTIAL"],
         "uses": {"HOUSE": YES, "APARTMENT": YES, "INSTITUTIONAL": YES, "COMMERCIAL": ASK, "MIXED": ASK, "ASSEMBLY": NO, "INDUSTRIAL": NO}},
        {"code": "C", "name": "Commercial", "nameTe": "వాణిజ్య ప్రాంతం", "landUses": ["COMMERCIAL"],
         "uses": {"HOUSE": ASK, "APARTMENT": YES, "INSTITUTIONAL": YES, "COMMERCIAL": YES, "MIXED": YES, "ASSEMBLY": YES, "INDUSTRIAL": NO}},
        {"code": "M", "name": "Mixed use", "nameTe": "మిశ్రమ వినియోగ ప్రాంతం", "landUses": ["MIXED"],
         "uses": {"HOUSE": YES, "APARTMENT": YES, "INSTITUTIONAL": YES, "COMMERCIAL": YES, "MIXED": YES, "ASSEMBLY": YES, "INDUSTRIAL": NO}},
        {"code": "I", "name": "Industrial", "nameTe": "పారిశ్రామిక ప్రాంతం", "landUses": ["INDUSTRIAL"],
         "uses": {"HOUSE": NO, "APARTMENT": NO, "INSTITUTIONAL": NO, "COMMERCIAL": YES, "MIXED": NO, "ASSEMBLY": NO, "INDUSTRIAL": YES}},
        {"code": "P", "name": "Public and semi-public", "nameTe": "ప్రజా వినియోగ ప్రాంతం", "landUses": ["PUBLIC"],
         "uses": {"HOUSE": NO, "APARTMENT": NO, "INSTITUTIONAL": YES, "COMMERCIAL": NO, "MIXED": NO, "ASSEMBLY": YES, "INDUSTRIAL": NO}},
        {"code": "G", "name": "Parks and green belt", "nameTe": "పార్కులు, హరిత ప్రాంతం", "landUses": ["GREEN"],
         "uses": {"HOUSE": NO, "APARTMENT": NO, "INSTITUTIONAL": NO, "COMMERCIAL": NO, "MIXED": NO, "ASSEMBLY": NO, "INDUSTRIAL": NO}},
    ],
    "uses": [
        {"code": "HOUSE", "name": "House", "nameTe": "ఇల్లు", "parkingPer100Sqm": 0},
        {"code": "APARTMENT", "name": "Apartment block", "nameTe": "అపార్ట్‌మెంట్", "parkingPer100Sqm": 1},
        {"code": "COMMERCIAL", "name": "Shops and offices", "nameTe": "దుకాణాలు, కార్యాలయాలు", "parkingPer100Sqm": 2},
        {"code": "MIXED", "name": "Shops below, homes above", "nameTe": "కింద దుకాణాలు, పైన ఇళ్లు", "parkingPer100Sqm": 1.5},
        {"code": "INSTITUTIONAL", "name": "School, college or hospital", "nameTe": "పాఠశాల, కళాశాల లేదా ఆసుపత్రి", "parkingPer100Sqm": 1.5},
        {"code": "ASSEMBLY", "name": "Function hall, cinema or place of worship", "nameTe": "ఫంక్షన్ హాల్, సినిమా లేదా ప్రార్థనా స్థలం", "parkingPer100Sqm": 3},
        {"code": "INDUSTRIAL", "name": "Factory or workshop", "nameTe": "ఫ్యాక్టరీ లేదా వర్క్‌షాప్", "parkingPer100Sqm": 0.5},
    ],
    # up to this height (m): gaps in front, behind and at each side (m)
    "gaps": [[7, 1.5, 1, 1], [10, 3, 1.5, 1.5], [15, 5, 3, 3], [18, 6, 5, 5], [30, 7, 7, 7], [45, 9, 9, 9], [999, 12, 12, 12]],
    # on a road up to this wide (m): the greatest height (m)
    "heightByRoad": [[6, 7], [9, 10], [12, 15], [18, 21], [24, 30], [30, 45], [999, 120]],
    # on a plot up to this size (sq m): the greatest part of it covered (%)
    "cover": [[200, 75], [500, 65], [1000, 55], [9999999, 50]],
    # on a road up to this wide (m): built-up area as a multiple of the plot. Empty: no limit of its own, as in the state's 2012 rules
    "floorAreaByRoad": [],
    "protected": [
        {"code": "LAKE", "name": "Lake or tank", "nameTe": "చెరువు లేదా కుంట", "group": "WATER", "by": "SIZE", "limits": [{"below": 10, "m": 9}, {"m": 30}], "effect": NO,
         "allowed": "Open space, walking and cycling tracks", "authority": "Irrigation and Revenue departments", "noc": "IRRIGATION", "nocName": "Irrigation department NOC",
         "source": "Telangana building rules: 30 m from the full tank level for 10 ha or more, 9 m below", "status": "KNOWN"},
        {"code": "RIVER", "name": "River", "nameTe": "నది", "group": "WATER", "m": 50, "effect": NO, "allowed": "Open uses only", "authority": "Irrigation department", "noc": "IRRIGATION",
         "nocName": "Irrigation department NOC", "source": "Telangana building rules: 50 m from the river's boundary", "status": "KNOWN"},
        {"code": "DRAIN", "name": "Drain, nala or canal", "nameTe": "నాలా లేదా కాలువ", "group": "WATER", "by": "WIDTH", "limits": [{"upTo": 10, "m": 2}, {"m": 9}], "effect": NO,
         "allowed": "Service roads and green strips", "authority": "Irrigation department and the city's storm water wing", "noc": "IRRIGATION", "nocName": "Irrigation department NOC",
         "source": "Telangana building rules: 9 m beside a drain wider than 10 m, 2 m beside others", "status": "KNOWN"},
        {"code": "WETLAND", "name": "Wetland", "nameTe": "చిత్తడి నేల", "group": "WATER", "m": 0, "effect": NO, "allowed": "As its management plan says", "authority": "State Wetland Authority", "noc": "WETLAND",
         "nocName": "State Wetland Authority permission", "source": "Wetlands Rules 2017: as notified", "status": "KNOWN"},
        {"code": "FLOOD", "name": "Low-lying or flooding area", "nameTe": "లోతట్టు లేదా వరద ప్రాంతం", "group": "WATER", "by": "GRADE",
         "limits": [{"grade": "HIGH", "m": 0, "effect": NO}, {"grade": "MEDIUM", "m": 0, "effect": "NOC"}, {"m": 0, "effect": "NOTE"}], "effect": "NOTE",
         "allowed": "Homes only above the flood level", "authority": "Water resources and disaster management", "noc": "FLOOD", "nocName": "Flood safety clearance",
         "source": "NDMA flood plain guidelines; the city grades each area", "status": "SAMPLE"},
        {"code": "FOREST", "name": "Forest", "nameTe": "అడవి", "group": "NATURE", "m": 0, "effect": NO, "allowed": "Green belt only", "authority": "State Forest Department", "noc": "FOREST", "nocName": "Forest department NOC",
         "source": "Forest (Conservation) Act 1980; the state sets any distance around it", "status": "SAMPLE"},
        {"code": "ECO", "name": "Eco-sensitive zone", "nameTe": "పర్యావరణ సున్నిత ప్రాంతం", "group": "NATURE", "m": 0, "effect": "NOC", "allowed": "As its notification says", "authority": "MoEFCC and the State Forest Department",
         "noc": "ECO", "nocName": "Eco-sensitive zone committee permission", "source": "As notified by MoEFCC", "status": "KNOWN"},
        {"code": "MONUMENT", "name": "Protected monument", "nameTe": "రక్షిత స్మారకం", "group": "HERITAGE", "m": 100, "effect": NO, "beyond": {"m": 200, "effect": "NOC"}, "allowed": "Repairs; new building further out with permission",
         "authority": "National Monuments Authority and ASI", "noc": "NMA", "nocName": "National Monuments Authority permission", "source": "AMASR Act: 100 m prohibited, and 200 m beyond it regulated", "status": "KNOWN"},
        {"code": "HERITAGE", "name": "Heritage building", "nameTe": "వారసత్వ భవనం", "group": "HERITAGE", "m": 30, "effect": "NOC", "allowed": "Work that keeps its look", "authority": "State heritage committee", "noc": "HERITAGE",
         "nocName": "Heritage committee permission", "source": "State heritage list; the distance is a sample", "status": "SAMPLE"},
        {"code": "AIRPORT", "name": "Airport height zone", "nameTe": "విమానాశ్రయ ఎత్తు పరిమితి ప్రాంతం", "group": "SAFETY", "m": 0, "effect": "HEIGHT", "allowed": "Buildings within the height allowed", "authority": "Airports Authority of India",
         "noc": "AAI", "nocName": "Airports Authority height clearance", "source": "AAI colour-coded zoning map", "status": "KNOWN"},
        {"code": "RAILWAY", "name": "Railway land", "nameTe": "రైల్వే భూమి", "group": "SAFETY", "m": 30, "effect": "NOC", "allowed": "With the railway's NOC", "authority": "The railway division", "noc": "RAILWAY", "nocName": "Railway NOC",
         "source": "The distance is a sample; the division gives its own", "status": "SAMPLE"},
        {"code": "HIGHWAY", "name": "Highway building line", "nameTe": "హైవే నిర్మాణ పరిమితి", "group": "SAFETY", "m": 40, "effect": "NOC", "allowed": "Within the building line rules", "authority": "NHAI or the state roads department", "noc": "HIGHWAY",
         "nocName": "Highway authority NOC", "source": "40 m from the centre line, a sample", "status": "SAMPLE"},
        {"code": "POWER", "name": "High-tension power line", "nameTe": "హై టెన్షన్ విద్యుత్ లైను", "group": "SAFETY", "by": "VOLTAGE",
         "limits": [{"upTo": 11, "m": 1.2}, {"upTo": 33, "m": 2}, {"upTo": 66, "m": 2.3}, {"upTo": 132, "m": 2.9}, {"upTo": 220, "m": 3.8}, {"m": 5.6}], "effect": NO, "allowed": "No structure within the clearance",
         "authority": "The transmission or distribution company", "noc": "POWER", "nocName": "Power company NOC", "source": "CEA safety regulations 2023, side clearance by voltage; the company confirms it", "status": "SAMPLE"},
        {"code": "PIPELINE", "name": "Oil or gas pipeline", "nameTe": "ఆయిల్ లేదా గ్యాస్ పైప్‌లైన్", "group": "SAFETY", "m": 9, "effect": NO, "allowed": "Nothing on the corridor", "authority": "The pipeline's operator", "noc": "PIPELINE",
         "nocName": "Pipeline operator's NOC", "source": "Pipelines Act 1962: no building on the right of use; its width is a sample", "status": "SAMPLE"},
        {"code": "DEFENCE", "name": "Defence land", "nameTe": "రక్షణ శాఖ భూమి", "group": "SAFETY", "m": 100, "effect": "NOC", "allowed": "With the Local Military Authority's NOC", "authority": "Local Military Authority", "noc": "DEFENCE",
         "nocName": "Local Military Authority NOC", "source": "As the Ministry of Defence notifies; the distance is a sample", "status": "SAMPLE"},
        {"code": "WASTE", "name": "Landfill, sewage plant or burial ground", "nameTe": "డంపింగ్ యార్డు, మురుగు శుద్ధి కేంద్రం లేదా శ్మశానం", "group": "SAFETY", "m": 100, "effect": NO, "allowed": "Green belt",
         "authority": "Pollution Control Board and the city", "noc": "PCB", "nocName": "Pollution Control Board consent", "source": "SWM Rules 2016; the distance is a sample", "status": "SAMPLE"},
        {"code": "HAZARD", "name": "Hazardous industry or store", "nameTe": "ప్రమాదకర పరిశ్రమ లేదా నిల్వ", "group": "SAFETY", "m": 100, "effect": "NOC", "allowed": "Restricted", "authority": "Factories department and PESO", "noc": "PESO",
         "nocName": "Factories department or PESO clearance", "source": "As notified; the distance is a sample", "status": "SAMPLE"},
        {"code": "NO_ADS", "name": "No-advertising zone", "nameTe": "ప్రకటనలు నిషేధించిన ప్రాంతం", "group": "ADS", "m": 0, "effect": "ADS", "allowed": "Everything but hoardings", "authority": "Town Planning", "noc": None, "nocName": None,
         "source": "The city's own list", "status": "SAMPLE"},
    ],
}

#: who a survey number belongs to; all but PRIVATE stop a layout or a regularisation
LAND_OWNERS = {
    "PRIVATE": ("Private land", "ప్రైవేటు భూమి"), "GOVERNMENT": ("Government land", "ప్రభుత్వ భూమి"), "ASSIGNED": ("Assigned land", "అసైన్డ్ భూమి"), "ENDOWMENT": ("Endowment land", "దేవాదాయ భూమి"),
    "WAQF": ("Waqf land", "వక్ఫ్ భూమి"), "CEILING": ("Land under ceiling proceedings", "సీలింగ్ భూమి"),
}
