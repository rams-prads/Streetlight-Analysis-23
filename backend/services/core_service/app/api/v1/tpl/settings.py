"""
What a council decides about planning, as data with the date it applies from. Values marked `isSample` are placeholders until the city gives its own; those
named after a law or an order follow it. Building rules and the distances around protected areas are not here: they are versioned sets of their own (rules.py).
"""
from typing import Any, Dict

DEFAULT_SETTINGS: Dict[str, Any] = {
    "integrationLinks": {
        "I-01": {"module": "Building Permissions: zone, road and protected areas of a plot", "direction": "Out", "enabled": True},
        "I-37": {"module": "Property Tax: plots, splits, joined plots, towers and door numbers", "direction": "Out", "enabled": True},
        "I-28": {"module": "Property Tax: buildings with less space around them than permitted, and enforcement costs", "direction": "Both", "enabled": True},
        "I-08": {"module": "Grievances: illegal buildings and encroachments", "direction": "Both", "enabled": True},
        "I-09": {"module": "Finance: charges, receipts and refunds posted to the ledger", "direction": "Out", "enabled": False},
        "I-32": {"module": "Engineering: road register", "direction": "In", "enabled": False},
        "I-17": {"module": "Legal Cases: violations taken to court", "direction": "Both", "enabled": False},
        "I-38": {"module": "Parks and Municipal Property: open spaces given to the city", "direction": "Out", "enabled": False},
    },
    # the module's own account codes; Finance maps each to its chart of accounts
    "accountHeads": {
        "CERTIFICATE_FEE": "AH-TPL-1101", "LAND_USE_FEE": "AH-TPL-1102", "LAYOUT_FEE": "AH-TPL-1103", "DEVELOPMENT": "AH-TPL-1104", "IMPACT": "AH-TPL-1105", "BETTERMENT": "AH-TPL-1106",
        "OPEN_SPACE": "AH-TPL-1107", "REGULARISATION": "AH-TPL-1108", "ADVERT_FEE": "AH-TPL-1109", "TOWER_FEE": "AH-TPL-1110", "RESTORATION": "AH-TPL-1111",
        "PENALTY": "AH-TPL-1201", "REMOVAL_COST": "AH-TPL-1202", "GOODS_CHARGE": "AH-TPL-1203", "CHEQUE_RETURN": "AH-TPL-1301",
        "GST": "AH-TPL-3301", "DEPOSIT": "AH-TPL-3401", "ADVANCE": "AH-TPL-3402", "REFUND": "AH-TPL-3403",
        "REBATE": "AH-TPL-2101", "TDR_USED": "AH-TPL-2102", "WRITE_OFF": "AH-TPL-2103", "CORRECTION": "AH-TPL-2104",
    },
    "gst": {"ADVERT": {"percent": 18, "name": "Permission for a hoarding or screen"}, "TOWER": {"percent": 0, "name": "Permission for a tower or cable"}, "OTHER": {"percent": 0, "name": "Planning fees and charges"}},
    "collect": {"counter": ["CASH", "UPI", "CARD", "CHEQUE", "DD"]},
    "chequeReturnCharge": 200,
    # days for the office to finish each kind of application (SRS section 25)
    "days": {"CERTIFICATE": 7, "LAND_USE": 60, "LAYOUT": 60, "WORKS": 30, "PLOTS": 15, "LRS": 60, "BRS": 30, "TDR": 30, "HOARDING": 15, "TOWER": 60, "ILLEGAL": 7, "ENCROACH": 7, "ADVERT_OUT": 7, "STREET": 15, "PAY": 30},
    # how far from the site a visit may be reported before it says so
    "visits": {"awayM": 150},
    "check": {"frontageM": 40, "nearM": 400},
    "certificate": {"fee": 500, "validMonths": 6, "isSample": True},
    "objections": {"days": 30, "source": "State town planning acts give at least 15 days; the council may give more"},
    # change of land use: a charge for each sq m by the new use
    "landUse": {"applicationFee": 2000, "perSqm": {"RESIDENTIAL": 25, "MIXED": 60, "COMMERCIAL": 100, "INDUSTRIAL": 40, "PUBLIC": 15, "GREEN": 0}, "isSample": True},
    "layout": {"scrutinyPerSqm": 5, "leastSiteSqm": 4000, "openSpacePercent": 10, "amenityPercent": 2.5, "leastRoadM": 9, "approachRoadM": 12, "leastPlotSqm": 125, "leastFrontM": 6, "mortgagePercent": 15,
               "worksMonths": 24, "isSample": True,
               # each stage of works that passes frees a share of the mortgaged plots
               "works": [{"code": "ROADS", "name": "Roads and footpaths", "nameTe": "రోడ్లు, ఫుట్‌పాత్‌లు", "freesPercent": 40}, {"code": "DRAINS", "name": "Drains and sewers", "nameTe": "కాలువలు, మురుగు పైపులు", "freesPercent": 25},
                         {"code": "WATER", "name": "Water supply", "nameTe": "నీటి సరఫరా", "freesPercent": 20}, {"code": "LIGHTS", "name": "Street lights and open spaces", "nameTe": "వీధి దీపాలు, ఖాళీ స్థలాలు", "freesPercent": 15}]},
    "plots": {"fee": 1000, "leastPlotSqm": 60, "leastFrontM": 4.5, "leastRoadM": 6, "isSample": True},
    # Layout Regularisation Scheme, 2020: basic charge by plot size, scaled by land value, and a share of land value for open space not given
    "lrs": {"applicationFee": 1000, "soldBefore": "2020-08-26", "basicPerSqm": [[100, 200], [300, 400], [500, 600], [9999999, 750]],
            "valuePercent": [[3000, 20], [5000, 30], [10000, 40], [20000, 50], [30000, 60], [50000, 80], [9999999999, 100]], "openSpacePercent": 14,
            "rebates": [{"from": "2026-10-01", "to": "2027-03-31", "percent": 25, "order": "Sample rebate window"}], "source": "Telangana LRS 2020 rules as published; the city confirms them", "isSample": True},
    # a building with deviations: what may be regularised, and the penalty for each sq m by use
    "brs": {"tolerancePercent": 5, "mostPercent": 25, "applicationFee": 1000, "perSqm": {"HOUSE": 600, "APARTMENT": 1000, "COMMERCIAL": 2000, "MIXED": 1500, "INSTITUTIONAL": 1000, "ASSEMBLY": 2000, "INDUSTRIAL": 1500}, "isSample": True},
    # charges when a permission is given, for each sq m of land or of built-up area
    "charges": {"isSample": True, "source": "Placeholder rates until the city enters its schedule", "tdrMayPayPercent": 50,
                "kinds": [{"code": "DEVELOPMENT", "name": "Development charge", "nameTe": "అభివృద్ధి ఛార్జీ", "on": "LAND", "perSqm": 40, "for": ["LAND_USE", "LAYOUT", "LRS"]},
                          {"code": "IMPACT", "name": "Impact fee", "nameTe": "ప్రభావ రుసుము", "on": "LAND", "perSqm": 60, "for": ["LAND_USE"], "uses": ["COMMERCIAL", "MIXED", "INDUSTRIAL"]},
                          {"code": "BETTERMENT", "name": "Betterment charge", "nameTe": "మెరుగుదల ఛార్జీ", "on": "LAND", "perSqm": 25, "for": ["LAYOUT", "PLOTS"]},
                          {"code": "OPEN_SPACE", "name": "Open space charge", "nameTe": "ఖాళీ స్థల ఛార్జీ", "on": "SHORT_OPEN_SPACE", "perSqm": 500, "for": ["LAYOUT"]}]},
    # rights earned for each sq m of land given up, and how a building draws them (GO 95 of 2026: half at permission, the rest before occupancy)
    "tdr": {"times": {"ROAD": 4, "HERITAGE": 1, "WATER": 2, "AMENITY": 2}, "permissionPercent": 50, "offerDays": 30, "isSample": True},
    "adverts": {
        "kinds": [{"code": "HOARDING", "name": "Hoarding", "nameTe": "హోర్డింగ్"}, {"code": "DIGITAL", "name": "Digital screen", "nameTe": "డిజిటల్ తెర"}, {"code": "SIGN", "name": "Large shop sign", "nameTe": "పెద్ద దుకాణ బోర్డు"},
                  {"code": "ARCH", "name": "Arch or bus shelter", "nameTe": "ఆర్చి లేదా బస్ షెల్టర్"}],
        "zones": [{"code": "A", "name": "Main roads"}, {"code": "B", "name": "Other roads"}],
        "yearlyPerSqm": {"HOARDING": {"A": 1200, "B": 700}, "DIGITAL": {"A": 3000, "B": 1800}, "SIGN": {"A": 600, "B": 400}, "ARCH": {"A": 900, "B": 600}},
        "deposit": 5000, "apartM": 50, "remindDays": 30, "bannerDays": 7, "bannerPerSqmDay": 10, "removalCost": 5000, "outFine": 10000, "isSample": True},
    "towers": {
        "kinds": [{"code": "GROUND", "name": "Tower on the ground", "nameTe": "నేలపై టవర్"}, {"code": "ROOF", "name": "Tower on a roof", "nameTe": "భవనంపై టవర్"}, {"code": "POLE", "name": "Pole or small cell", "nameTe": "స్తంభం లేదా స్మాల్ సెల్"},
                  {"code": "CABLE", "name": "Cable under or over a road", "nameTe": "రోడ్డు కింద లేదా పైన కేబుల్"}],
        "fees": {"GROUND": 10000, "ROOF": 10000, "POLE": 1000, "CABLE": 1000}, "restorePerM": {"BT": 1500, "CC": 2200, "PAVED": 1800, "EARTH": 300},
        "surfaces": [{"code": "BT", "name": "Tar road"}, {"code": "CC", "name": "Concrete road"}, {"code": "PAVED", "name": "Paved footpath"}, {"code": "EARTH", "name": "Earth"}],
        "source": "Right of Way Rules 2024 limit what may be charged; the amounts are samples", "isSample": True},
    # notices in the order the law requires; the next one opens when the last was served and its days are over. `days` 0: nothing to wait for
    "notices": {
        "ILLEGAL": [{"code": "SHOW_CAUSE", "name": "Stop-work and show-cause notice", "nameTe": "పని నిలిపివేత, సంజాయిషీ నోటీసు", "days": 7, "mayAnswer": True, "says": "Stop the work now. Say in writing, within the days given, why the unauthorised part should not be removed."},
                    {"code": "ORDER", "name": "Speaking order", "nameTe": "నిర్ణయ ఉత్తర్వు", "days": 15, "mayAnswer": False, "says": "Your answer, or your silence, has been considered. Remove the unauthorised part yourself within the days given."},
                    {"code": "FINAL", "name": "Final notice of sealing or demolition", "nameTe": "సీలు లేదా కూల్చివేత తుది నోటీసు", "days": 3, "mayAnswer": False, "says": "The city will seal or remove the unauthorised part after the days given. You pay the cost."}],
        "ENCROACH": [{"code": "NOTICE", "name": "Notice to clear public land", "nameTe": "ప్రభుత్వ స్థలం ఖాళీ చేయాలని నోటీసు", "days": 7, "mayAnswer": True, "says": "Clear the public land within the days given."},
                     {"code": "FINAL", "name": "Final notice before removal", "nameTe": "తొలగింపునకు ముందు తుది నోటీసు", "days": 2, "mayAnswer": False, "says": "The city will clear the land after the days given and keep what it takes away."}],
        "ADVERT_OUT": [{"code": "NOTICE", "name": "Notice to take down an advertisement", "nameTe": "ప్రకటన తొలగించాలని నోటీసు", "days": 3, "mayAnswer": True, "says": "Take the advertisement and its frame down within the days given, or show the permission for it. After that the city takes it down at your cost."}],
        "source": "Telangana Municipalities Act and the state's enforcement orders; the city confirms the days", "isSample": True},
    "illegal": {"finePerSqm": 1000, "isSample": True},
    "encroach": {"kinds": [{"code": "ROAD", "name": "Road", "nameTe": "రోడ్డు"}, {"code": "FOOTPATH", "name": "Footpath", "nameTe": "ఫుట్‌పాత్"}, {"code": "DRAIN", "name": "Drain or nala", "nameTe": "కాలువ లేదా నాలా"}, {"code": "OPEN_SPACE", "name": "Park or open space", "nameTe": "పార్కు లేదా ఖాళీ స్థలం"}, {"code": "LAND", "name": "Other public land", "nameTe": "ఇతర ప్రభుత్వ స్థలం"}],
                 "keepDays": 30, "returnCharge": 500, "removalCost": 2000, "isSample": True},
    "streets": {"start": 1, "sides": "ODD_LEFT", "useWard": True},
    # people for each one of these, and the walk to it; from URDPFI 2014, for the city to confirm
    "norms": [{"code": "SCHOOL", "name": "Schools", "peoplePerOne": 5000, "withinM": 1000}, {"code": "HOSPITAL", "name": "Clinics and hospitals", "peoplePerOne": 15000, "withinM": 2000},
              {"code": "PARK", "name": "Parks", "peoplePerOne": 5000, "withinM": 800}, {"code": "MARKET", "name": "Markets", "peoplePerOne": 15000, "withinM": 1500}],
    "people": {"perHome": 4.3, "wards": {}, "source": "Homes on the tax roll, times people in a home, where the census count of a ward is not entered"},
}

SETTING_TEXT = {
    "integrationLinks": ("Links with other modules", "What is sent to and taken from each"), "accountHeads": ("Account codes", "The code each kind of money is posted under; Finance maps them to its accounts"),
    "gst": ("GST", "The tax on each kind of fee"), "collect": ("Ways to pay", "What the counter takes"), "chequeReturnCharge": ("Returned cheque", "Charge for a cheque the bank returns"),
    "days": ("Time limits", "Days to finish each kind of application"), "visits": ("Site visits", "How near the site a visit is reported from"), "check": ("Plot check", "How far around a plot the map is read"),
    "certificate": ("Land-use certificate", "Its fee and how long it stands"), "objections": ("Objections", "Days people have to object to a plan"), "landUse": ("Change of land use", "Fees by the new use"),
    "layout": ("Layouts", "Least sizes, open space, mortgage and works"), "plots": ("Splitting and joining plots", "Least sizes and the fee"), "lrs": ("Old layouts (LRS)", "Who may apply, charges and rebates"),
    "brs": ("Buildings with deviations", "What may be regularised and the penalty"), "charges": ("Development charges", "Rates for each sq m, and how much rights may pay"), "tdr": ("Development rights (TDR)", "Rights earned for land given up"),
    "adverts": ("Hoardings", "Kinds, zones, yearly rates and distances"), "towers": ("Towers and cables", "Fees and the cost of mending roads"), "notices": ("Notices", "The legal order of notices and the days for each"),
    "illegal": ("Illegal construction", "The fine for each sq m"), "encroach": ("Encroachments", "Kinds of public land, and goods taken away"), "streets": ("Door numbers", "Where numbers start and on which side"),
    "norms": ("What each ward should have", "People for each school, clinic, park and market"), "people": ("People in each ward", "Census counts, where the city has them"),
}
#: the city adds its own keys to these
OPEN_MAPS = {"people", "landUse"}
