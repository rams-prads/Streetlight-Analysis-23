"""What a city decides about its stores. Every value is a sample until the city sets its own; accounts and functions come from its Finance chart."""
from typing import Any, Dict, Tuple

GFR = "General Financial Rules 2017, as amended in July 2024"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "integrationLinks": {
        "I-13": {"module": "Finance: stock value, orders and supplier bills", "direction": "Both ways", "enabled": False},
        "I-14": {"module": "Water: material for complaints and repairs", "direction": "In", "enabled": True},
        "I-15": {"module": "Payroll and HR: workers for safety gear and tools", "direction": "In", "enabled": False},
        "I-16": {"module": "Document Management: quotations, minutes and tender papers", "direction": "Out", "enabled": False},
        "E-10": {"module": "Government e-Marketplace (GeM)", "direction": "Both ways", "enabled": False},
        "E-15": {"module": "Where vehicles went, from Water’s tanker trips", "direction": "In", "enabled": True},
        "E-57": {"module": "E-auction portal", "direction": "Out", "enabled": False},
    },
    "valuation": {"method": "AVERAGE"},
    "categories": [
        {"code": "CONSUMABLE", "name": "Consumables"}, {"code": "SPARE", "name": "Spare parts"}, {"code": "TOOL", "name": "Tools"}, {"code": "PPE", "name": "Safety gear and uniforms"},
        {"code": "FUEL", "name": "Fuel and oils"}, {"code": "CONSTRUCTION", "name": "Construction material"}, {"code": "ELECTRICAL", "name": "Electrical"},
        {"code": "GARDEN", "name": "Garden inputs"}, {"code": "CHEMICAL", "name": "Water treatment chemicals"}, {"code": "PIPE", "name": "Pipes and fittings"},
        {"code": "OFFICE", "name": "Office and stationery"}, {"code": "EQUIPMENT", "name": "Equipment"},
    ],
    # who asks, who decides for them, and the Finance function their use is charged to
    "departments": [
        {"code": "WATER", "name": "Water and sewerage", "function": "", "officers": ["water_officer"], "staff": ["water_field_staff"]},
        {"code": "SANITATION", "name": "Sanitation and solid waste", "function": "", "officers": ["sanitary_inspector"], "staff": ["sanitation_staff"]},
        {"code": "ENGINEERING", "name": "Engineering", "function": "", "officers": ["department_officer"], "staff": []},
        {"code": "LIGHTING", "name": "Street lights", "function": "", "officers": ["department_officer"], "staff": []},
        {"code": "PARKS", "name": "Parks", "function": "", "officers": ["department_officer"], "staff": []},
        {"code": "OFFICE", "name": "Offices and administration", "function": "", "officers": ["stores_officer"], "staff": []},
    ],
    # accounts by their code in Finance; a category without a line of its own uses the first two
    "accounts": {"stock": "", "use": "", "opening": "", "scrapIncome": "", "bank": "", "fund": "", "function": "", "penalty": "", "byCategory": []},
    "approvals": {"requestOfficerUpTo": 25000, "correctionOfficerUpTo": 5000, "purchaseOfficerUpTo": 50000},
    "days": {"decideRequest": 2, "transfer": 2, "inspect": 3, "expiryWarn": 60, "safety": 15, "safetyVital": 30, "orderCovers": 60, "useLooksBack": 180, "slowAfter": 180},
    "abc": {"a": 70, "b": 90},
    "buying": {
        "rules": [
            {"code": "CONTRACT", "name": "Order on the rate contract", "contract": True, "quotes": 0, "minutes": False, "why": "Every item is on a rate contract that is in force"},
            {"code": "GEM_DIRECT", "name": "Buy directly on GeM", "gem": True, "upTo": 50000, "quotes": 0, "minutes": False, "why": "On GeM, and not more than ₹50,000"},
            {"code": "GEM_L1", "name": "Lowest price on GeM", "gem": True, "over": 50000, "upTo": 1000000, "quotes": 3, "minutes": False, "why": "On GeM, above ₹50,000 and up to ₹10 lakh: compare at least 3 makers"},
            {"code": "GEM_BID", "name": "Bid or reverse auction on GeM", "gem": True, "over": 1000000, "quotes": 3, "minutes": True, "tender": True, "why": "On GeM, above ₹10 lakh"},
            {"code": "DIRECT", "name": "Buy without quotations", "gem": False, "upTo": 50000, "quotes": 0, "minutes": False, "why": "Not on GeM, and not more than ₹50,000"},
            {"code": "COMMITTEE", "name": "Purchase committee", "gem": False, "over": 50000, "upTo": 500000, "quotes": 3, "minutes": True, "why": "Not on GeM, above ₹50,000 and up to ₹5 lakh"},
            {"code": "LIMITED", "name": "Limited tender", "gem": False, "over": 500000, "below": 5000000, "quotes": 3, "minutes": True, "tender": True, "why": "Not on GeM, above ₹5 lakh and below ₹50 lakh"},
            {"code": "OPEN", "name": "Open tender", "gem": False, "from": 5000000, "quotes": 1, "minutes": True, "tender": True, "why": "₹50 lakh or more"},
            {"code": "SINGLE", "name": "Single supplier", "byHand": True, "quotes": 1, "minutes": True, "why": "Only one firm makes it, or it is an emergency. Chosen by hand, with the reason"},
        ],
        "basis": GFR, "splitDays": 90, "committeeMembers": 3, "penaltyPercentAWeek": 0.5, "penaltyMostPercent": 10, "orderDays": 15,
    },
    # what each kind of worker is due: how many of an item, and after how many months again
    "gear": [
        {"kind": "SANITATION", "name": "Sanitation worker", "items": [{"item": "", "quantity": 1, "months": 6}]},
        {"kind": "SEWER", "name": "Sewer and drain worker", "items": []}, {"kind": "WATER", "name": "Water line worker", "items": []},
        {"kind": "ELECTRICAL", "name": "Electrician", "items": []}, {"kind": "GARDENER", "name": "Gardener", "items": []}, {"kind": "DRIVER", "name": "Driver", "items": []},
    ],
    "tools": {"returnDays": 7, "recoverPercent": 100},
    "fuel": {"offByPercent": 20, "tripsAtLeastPercent": 50, "kinds": [
        {"code": "TANKER", "name": "Water tanker"}, {"code": "TIPPER", "name": "Tipper or lorry"}, {"code": "AUTO", "name": "Waste collection auto"}, {"code": "CAR", "name": "Car or jeep"},
        {"code": "MACHINE", "name": "Loader, excavator or generator"}]},
    "counts": {"byItself": True, "monthsA": 1, "monthsB": 3, "monthsC": 12, "atOnce": 20, "days": 7},
    # these kinds, and anything hazardous, are never auctioned
    "disposal": {"recyclerOnly": ["ELECTRICAL"], "boardMembers": 3},
    "finance": {"autoVoucher": True, "everySupplyBillNeedsReceipt": False},
}

SETTING_TEXT: Dict[str, Tuple[str, str]] = {
    "integrationLinks": ("Links to other modules", "Which modules and services Stores works with"),
    "valuation": ("How stock is valued", "AVERAGE for the weighted average cost, or FIFO for first in, first out"),
    "categories": ("Kinds of item", "The list items are sorted by"),
    "departments": ("Departments", "Who asks for material, who approves it for them, and the Finance function it is charged to"),
    "accounts": ("Finance accounts", "The accounts stock, its use and scrap sales are kept in, by their code in Finance; `penalty` is the code of the deduction a late supplier’s bill gets"),
    "approvals": ("Approval limits", "Up to how many rupees an officer may approve; above it goes to the Commissioner"),
    "days": ("Days allowed", "Days for each step, for the expiry warning, and for working out reorder levels"),
    "abc": ("Ranking by money spent", "Items that make up the first 70% of the money are A, up to 90% are B"),
    "buying": ("Buying rules", "The route for each value, quotations needed, and the penalty for late delivery"),
    "gear": ("Safety gear and uniforms", "What each kind of worker is due, and how often"),
    "tools": ("Tools", "Days a tool may be kept, and how much of its price is recovered when lost"),
    "fuel": ("Fuel", "How far above normal a vehicle’s fuel use may be before it is marked, and how much of what its meter shows has to be on recorded trips"),
    "counts": ("Counting", "Months between counts for A, B and C items, and whether the counts that are due are started every night"),
    "disposal": ("Disposal", "How many sit on the condemnation board, and the kinds of item that only an authorised recycler may take"),
    "finance": ("Working with Finance", "Whether the nightly voucher is prepared, and whether every supply bill needs goods received in Stores"),
}
# lists and tables whose rows a city may add to freely
OPEN_MAPS = {"integrationLinks", "accounts", "buying"}
