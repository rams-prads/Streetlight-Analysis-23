"""What the Building Permissions tests share: the Town Planning kit, since the two modules work the same applications."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tpl"))
from tpl_kit import *  # noqa: E402,F401,F403

HOUSE = {"projectName": "Test house", "address": "Postal Colony, Hanamkonda", "zone": "R", "buildingUse": "HOUSE", "plotSqm": 200, "roadWidthM": 9, "heightM": 9, "floors": 3, "groundCoverSqm": 120, "builtUpSqm": 330,
         "setbackFrontM": 3, "setbackRearM": 1.5, "setbackSideM": 1.5, "parkingSlots": 1, "applicantName": "K. Venkateshwarlu", "applicantMobile": "9000000101", "selfCertified": True}
BLOCK = {**HOUSE, "projectName": "Test apartments", "buildingUse": "APARTMENT", "plotSqm": 1800, "roadWidthM": 18, "heightM": 17, "floors": 5, "groundCoverSqm": 900, "builtUpSqm": 4500, "setbackFrontM": 6, "setbackRearM": 5,
         "setbackSideM": 5, "parkingSlots": 48}
