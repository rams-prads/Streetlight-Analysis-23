"""What a permission costs, by the city's own table (SRS TPL-FR-011, 016 to 018). Decimals only; every line is worked out to the rupee."""
import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from app.core.tpl_calc import ZERO, money, row_for, share_of, worth


@dataclass(frozen=True)
class Line:
    """One charge: the account it goes to, what the person reads, and how it was worked out."""
    component: str
    text: str
    text_te: str
    amount: Decimal
    how: str


def charge_lines(rules: Dict[str, Any], kind: str, land_sqm: float, use: Optional[str] = None, short_open_sqm: float = 0) -> List[Line]:
    """The charges the table puts on a kind of application: on the land, or on the open space it should have left and did not."""
    out = []
    for k in rules["kinds"]:
        if kind not in k["for"] or (k.get("uses") and use not in k["uses"]):
            continue
        size = short_open_sqm if k["on"] == "SHORT_OPEN_SPACE" else land_sqm
        amount = worth(k["perSqm"], round(size, 2))
        if amount > 0:
            out.append(Line(k["code"], k["name"], k.get("nameTe") or k["name"], amount, f"{size:,.2f} sq m at Rs {k['perSqm']:g}"))
    return out


def rebate_on(windows: Sequence[Dict[str, Any]], day: datetime.date) -> Optional[Dict[str, Any]]:
    """The rebate open on a day; of two, the larger."""
    open_now = [w for w in windows if datetime.date.fromisoformat(w["from"]) <= day <= datetime.date.fromisoformat(w["to"])]
    return max(open_now, key=lambda w: float(w["percent"]), default=None)


def lrs_lines(rules: Dict[str, Any], plot_sqm: float, value_per_sqm: Any, open_space_given: bool) -> List[Line]:
    """
    Regularising a plot in an old layout: a basic charge by the size of the plot, of which the value of the land decides the share to pay, and a part of the
    land's value for the open space the layout never gave.
    """
    basic = float(row_for(rules["basicPerSqm"], plot_sqm)[1])
    percent = float(row_for(rules["valuePercent"], float(value_per_sqm))[1])
    out = [Line("REGULARISATION", "Regularisation charge", "క్రమబద్ధీకరణ ఛార్జీ", share_of(worth(basic, plot_sqm), percent), f"{plot_sqm:,.2f} sq m at Rs {basic:g}, {percent:g}% of it for land worth Rs {float(value_per_sqm):,.0f} a sq m")]
    if not open_space_given:
        share = float(rules["openSpacePercent"])
        out.append(Line("OPEN_SPACE", "Open space charge", "ఖాళీ స్థల ఛార్జీ", share_of(worth(value_per_sqm, plot_sqm), share), f"{share:g}% of the land's value"))
    return [x for x in out if x.amount > 0]


def advert_fee(rules: Dict[str, Any], kind: str, zone: str, size_sqm: float) -> Decimal:
    """A year's fee for an advertisement by its kind, zone and size."""
    return worth(rules["yearlyPerSqm"][kind][zone], round(size_sqm, 2))


def total(lines: Sequence[Line]) -> Decimal:
    return money(sum((x.amount for x in lines), ZERO))
