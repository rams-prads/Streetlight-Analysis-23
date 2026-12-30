"""What Inventory and Stores is sent (SRS Module 17). Money and quantities are Decimal; items, stores and shelves go by their codes; a paper is the name the upload gave it."""
import datetime
from decimal import Decimal
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

MOBILE = r"^[6-9][0-9]{9}$"
CODE = r"^[0-9A-Za-z][0-9A-Za-z\-]*$"


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_nothing(cls, value: Any, info):
        """An empty box in a form is an answer not given."""
        return None if value == "" and not cls.model_fields[info.field_name].is_required() else value


def Quantity(**kw):
    return Field(gt=0, max_digits=13, decimal_places=3, **kw)


def Money(**kw):
    return Field(ge=0, max_digits=15, decimal_places=2, **kw)


class ReasonIn(CamelModel):
    reason: str = Field(min_length=5, max_length=500)


class DecideIn(CamelModel):
    approve: bool
    note: Optional[str] = Field(None, max_length=500)

    @model_validator(mode="after")
    def _why_not(self):
        if not self.approve and len(self.note or "") < 5:
            raise ValueError("Say why it is refused.")
        return self


class SettingIn(CamelModel):
    value: Any
    reason: str = Field(min_length=5, max_length=500)
    effective_from: Optional[datetime.date] = None


# ---- items and stores -------------------------------------------------------------------------------------------------

class ItemIn(CamelModel):
    code: str = Field(min_length=2, max_length=30, pattern=CODE)
    name: str = Field(min_length=3, max_length=150)
    name_te: Optional[str] = Field(None, max_length=200)
    unit: str = Field(min_length=1, max_length=20)
    category: str = Field(min_length=2, max_length=20)
    is_asset: bool = False
    shelf_days: Optional[int] = Field(None, ge=1, le=7300)
    hazardous: bool = False
    care_note: Optional[str] = Field(None, max_length=300)
    gem_category: Optional[str] = Field(None, max_length=150)
    hsn: Optional[str] = Field(None, pattern=r"^[0-9]{4,8}$")
    need: Literal["V", "E", "D"] = "E"
    min_qty: Decimal = Field(Decimal(0), ge=0, max_digits=13, decimal_places=3)
    reorder_qty: Decimal = Field(Decimal(0), ge=0, max_digits=13, decimal_places=3)
    max_qty: Decimal = Field(Decimal(0), ge=0, max_digits=13, decimal_places=3)
    lead_days: int = Field(15, ge=0, le=365)
    rate: Decimal = Field(Decimal(0), ge=0, max_digits=15, decimal_places=2)
    gst_percent: Decimal = Field(Decimal(18), ge=0, le=40, max_digits=4, decimal_places=2)
    is_active: bool = True

    @model_validator(mode="after")
    def _in_order(self):
        if not (self.min_qty <= self.reorder_qty or not self.reorder_qty) or (self.max_qty and self.max_qty < self.reorder_qty):
            raise ValueError("The least comes first, then the reorder level, then the most.")
        if self.hazardous and not self.care_note:
            raise ValueError("Say how a hazardous item is kept and handled.")
        return self


class FileIn(CamelModel):
    csv: str = Field(min_length=10, max_length=2_000_000)


class StoreIn(CamelModel):
    code: str = Field(min_length=2, max_length=20, pattern=CODE)
    name: str = Field(min_length=3, max_length=120)
    kind: Literal["CENTRAL", "ZONAL", "WARD", "SITE"]
    ward_id: Optional[str] = None
    address: Optional[str] = Field(None, max_length=300)
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    keepers: List[str] = Field(default_factory=list, max_length=20)
    phone: Optional[str] = Field(None, pattern=MOBILE)
    job_ref: Optional[str] = Field(None, max_length=60)
    is_active: bool = True


class BinIn(CamelModel):
    code: str = Field(min_length=1, max_length=20, pattern=CODE)
    name: Optional[str] = Field(None, max_length=120)
    is_active: bool = True


class OpeningLine(CamelModel):
    item: str
    quantity: Decimal = Quantity()
    value: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    bin: Optional[str] = None
    lot_no: Optional[str] = Field(None, max_length=40)
    expires_on: Optional[datetime.date] = None


class OpeningIn(CamelModel):
    store: str
    lines: List[OpeningLine] = Field(min_length=1, max_length=500)


class ShelfIn(CamelModel):
    quantity: Decimal = Quantity()
    to_bin: Optional[str] = None


class LockIn(CamelModel):
    quantity: Decimal = Quantity()
    reason: str = Field(min_length=5, max_length=200)


class CorrectionIn(CamelModel):
    stock_id: str
    kind: Literal["DAMAGED", "EXPIRED", "LOST"]
    quantity: Decimal = Quantity()
    reason: str = Field(min_length=5, max_length=500)
    papers: List[str] = Field(default_factory=list, max_length=5)


# ---- asking and giving ------------------------------------------------------------------------------------------------

class RequestLineIn(CamelModel):
    item: str
    quantity: Decimal = Quantity()


JobType = Literal["WATER_COMPLAINT", "WORK", "VEHICLE", "OFFICE", "OTHER"]


class RequestIn(CamelModel):
    department: str
    job_type: JobType = "OTHER"
    job_ref: Optional[str] = Field(None, max_length=60)
    job_title: Optional[str] = Field(None, max_length=250)
    ward_id: Optional[str] = None
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    needed_by: datetime.date
    urgent: bool = False
    note: Optional[str] = Field(None, max_length=500)
    lines: List[RequestLineIn] = Field(min_length=1, max_length=50)
    client_key: Optional[str] = Field(None, max_length=60)


class ApprovedLine(CamelModel):
    line_no: int = Field(ge=1)
    quantity: Decimal = Field(ge=0, max_digits=13, decimal_places=3)


class RequestDecideIn(DecideIn):
    store: Optional[str] = None
    lines: List[ApprovedLine] = Field(default_factory=list, max_length=50)


class GiveLine(CamelModel):
    line_no: int = Field(ge=1)
    quantity: Decimal = Quantity()
    bin: Optional[str] = None
    lot_no: Optional[str] = Field(None, max_length=40)


class GiveIn(CamelModel):
    store: str
    given_to: str = Field(min_length=2, max_length=150)
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    lines: List[GiveLine] = Field(min_length=1, max_length=50)
    client_key: Optional[str] = Field(None, max_length=60)


class SlipLineIn(CamelModel):
    line_id: str
    quantity: Decimal = Quantity()
    bin: Optional[str] = None
    damaged: bool = False


class SlipPartIn(CamelModel):
    """What was used, or brought back."""
    lines: List[SlipLineIn] = Field(min_length=1, max_length=50)
    note: Optional[str] = Field(None, max_length=300)


class TransferLineIn(CamelModel):
    item: str
    quantity: Decimal = Quantity()


class TransferIn(CamelModel):
    from_store: str
    to_store: str
    reason: str = Field(min_length=5, max_length=300)
    carried_by: Optional[str] = Field(None, max_length=150)
    vehicle_no: Optional[str] = Field(None, max_length=20)
    lines: List[TransferLineIn] = Field(min_length=1, max_length=50)


class ArrivedLine(CamelModel):
    line_id: str
    quantity: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    bin: Optional[str] = None
    note: Optional[str] = Field(None, max_length=300)


class ArrivedIn(CamelModel):
    lines: List[ArrivedLine] = Field(min_length=1, max_length=100)


class TransitLossIn(ReasonIn):
    line_id: str
    quantity: Decimal = Quantity()


# ---- buying -------------------------------------------------------------------------------------------------------------

class LevelIn(CamelModel):
    item: str
    min_qty: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    reorder_qty: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    max_qty: Decimal = Field(ge=0, max_digits=13, decimal_places=3)

    @model_validator(mode="after")
    def _in_order(self):
        if self.min_qty > self.reorder_qty or self.reorder_qty > self.max_qty:
            raise ValueError("The least comes first, then the reorder level, then the most.")
        return self


class LevelsIn(CamelModel):
    levels: List[LevelIn] = Field(min_length=1, max_length=500)


class PlanIn(CamelModel):
    year: str = Field(pattern=r"^20[0-9]{2}-[0-9]{2}$")
    growth_percent: Decimal = Field(Decimal(0), ge=-50, le=200, max_digits=5, decimal_places=2)


class PlanLineIn(CamelModel):
    department: str
    item: str
    quantity: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    note: Optional[str] = Field(None, max_length=300)


class ContractLineIn(CamelModel):
    item: str
    rate: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    gst_percent: Decimal = Field(Decimal(18), ge=0, le=40, max_digits=4, decimal_places=2)


class ContractIn(CamelModel):
    contract_no: str = Field(min_length=2, max_length=60)
    vendor_id: str
    valid_from: datetime.date
    valid_to: datetime.date
    delivery_days: int = Field(15, ge=1, le=365)
    lines: List[ContractLineIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _dates(self):
        if self.valid_to <= self.valid_from:
            raise ValueError("The last day comes after the first.")
        return self


class PurchaseLineIn(CamelModel):
    item: str
    quantity: Decimal = Quantity()
    spec: Optional[str] = Field(None, max_length=500)


class PurchaseIn(CamelModel):
    title: str = Field(min_length=5, max_length=200)
    reason: str = Field(min_length=5, max_length=500)
    store: str
    needed_by: datetime.date
    on_gem: bool = False
    lines: List[PurchaseLineIn] = Field(min_length=1, max_length=50)


class RouteIn(CamelModel):
    """The route as the officer settles it: another than the rules propose needs a reason."""
    route: str
    reason: Optional[str] = Field(None, max_length=500)
    reference: Optional[str] = Field(None, max_length=80)
    split_reason: Optional[str] = Field(None, max_length=500)
    few_quotes_reason: Optional[str] = Field(None, max_length=500)


class QuoteLineIn(CamelModel):
    line_no: int = Field(ge=1)
    rate: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    gst_percent: Decimal = Field(Decimal(18), ge=0, le=40, max_digits=4, decimal_places=2)


class QuoteIn(CamelModel):
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = Field(None, min_length=3, max_length=150)
    maker: Optional[str] = Field(None, max_length=150)
    reference: Optional[str] = Field(None, max_length=80)
    quoted_on: datetime.date
    valid_until: Optional[datetime.date] = None
    delivery_days: int = Field(ge=1, le=730)
    accepted: bool = True
    refusal: Optional[str] = Field(None, max_length=300)
    file: Optional[str] = None
    lines: List[QuoteLineIn] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _whole(self):
        if not self.vendor_id and not self.vendor_name:
            raise ValueError("Say who the supplier is.")
        if not self.accepted and len(self.refusal or "") < 5:
            raise ValueError("Say what the offer does not meet.")
        if self.valid_until and self.valid_until < self.quoted_on:
            raise ValueError("The offer ends after the day it was made.")
        return self


class ChooseIn(CamelModel):
    quote_id: str
    reason: Optional[str] = Field(None, max_length=500)


class MemberIn(CamelModel):
    name: str = Field(min_length=3, max_length=150)
    post: str = Field(min_length=2, max_length=100)


class MinutesIn(CamelModel):
    met_on: datetime.date
    text: str = Field(min_length=20, max_length=5000)
    members: List[MemberIn] = Field(min_length=1, max_length=15)
    papers: List[str] = Field(default_factory=list, max_length=5)


class PurchaseDecideIn(DecideIn):
    send_back: bool = False
    over_budget_reason: Optional[str] = Field(None, max_length=500)


class DueIn(CamelModel):
    line_no: int = Field(ge=1)
    due_on: datetime.date
    quantity: Decimal = Quantity()


class OrderIn(CamelModel):
    """`due`: a schedule; left out, all of it is due after the days the supplier offered."""
    vendor_id: Optional[str] = None
    gem_no: Optional[str] = Field(None, max_length=60)
    terms: Optional[str] = Field(None, max_length=2000)
    percent_a_week: Optional[Decimal] = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    most_percent: Optional[Decimal] = Field(None, ge=0, le=100, max_digits=5, decimal_places=2)
    due: List[DueIn] = Field(default_factory=list, max_length=200)


class ExtendIn(ReasonIn):
    due_on: datetime.date


class CameLine(CamelModel):
    line_no: int = Field(ge=1)
    challan_qty: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    counted: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    lot_no: Optional[str] = Field(None, max_length=40)
    expires_on: Optional[datetime.date] = None
    bin: Optional[str] = None


class CameIn(CamelModel):
    challan_no: str = Field(min_length=1, max_length=60)
    challan_on: datetime.date
    came_on: datetime.date
    vehicle_no: Optional[str] = Field(None, max_length=20)
    lines: List[CameLine] = Field(min_length=1, max_length=100)
    papers: List[str] = Field(default_factory=list, max_length=5)
    client_key: Optional[str] = Field(None, max_length=60)


class InspectLine(CamelModel):
    line_id: str
    accepted: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    reason: Optional[str] = Field(None, max_length=300)
    lot_no: Optional[str] = Field(None, max_length=40)
    expires_on: Optional[datetime.date] = None
    bin: Optional[str] = None


class InspectIn(CamelModel):
    how: Literal["LOOKED", "TESTED"] = "LOOKED"
    lab_name: Optional[str] = Field(None, max_length=150)
    lab_report: Optional[str] = Field(None, max_length=80)
    note: Optional[str] = Field(None, max_length=500)
    lines: List[InspectLine] = Field(min_length=1, max_length=100)
    papers: List[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _test(self):
        if self.how == "TESTED" and not (self.lab_name and self.lab_report):
            raise ValueError("Give the laboratory and the number of its report.")
        return self


class SentBackIn(CamelModel):
    on: datetime.date
    note: Optional[str] = Field(None, max_length=300)


# ---- vehicles and fuel ------------------------------------------------------------------------------------------------


class VehicleIn(CamelModel):
    reg_no: str = Field(min_length=2, max_length=20, pattern=r"^[0-9A-Za-z][0-9A-Za-z \-]*$")
    name: str = Field(min_length=3, max_length=120)
    kind: str
    department: str
    fuel: str
    meter: Literal["KM", "HOURS"] = "KM"
    normal: Decimal = Field(gt=0, le=1000, max_digits=7, decimal_places=2)
    tank_litres: Decimal = Quantity()
    card_no: Optional[str] = Field(None, max_length=40)
    month_limit: Optional[Decimal] = Field(None, gt=0, max_digits=13, decimal_places=3)
    driver: Optional[str] = Field(None, max_length=150)
    water_vehicle: Optional[str] = Field(None, max_length=20)
    is_active: bool = True


class FillIn(CamelModel):
    how: Literal["CARD", "COUPON", "STORE"]
    filled_on: datetime.date
    litres: Decimal = Quantity()
    amount: Optional[Decimal] = Field(None, gt=0, max_digits=15, decimal_places=2)
    coupon_no: Optional[str] = Field(None, max_length=40)
    slip_no: Optional[str] = Field(None, max_length=40)
    pump: Optional[str] = Field(None, max_length=150)
    store: Optional[str] = None
    full_tank: bool = True
    reading: Optional[Decimal] = Field(None, ge=0, max_digits=11, decimal_places=1)
    no_reading_because: Optional[str] = Field(None, min_length=5, max_length=200)
    new_meter: bool = False
    driver: Optional[str] = Field(None, max_length=150)
    papers: List[str] = Field(default_factory=list, max_length=3)
    client_key: Optional[str] = Field(None, max_length=60)

    @model_validator(mode="after")
    def _complete(self):
        if self.how == "STORE" and not self.store:
            raise ValueError("Choose the store the fuel comes from.")
        if self.how == "COUPON" and not self.coupon_no:
            raise ValueError("Give the number of the coupon.")
        if self.how == "CARD" and not self.slip_no:
            raise ValueError("Give the number of the pump’s bill.")
        if self.how != "STORE" and self.amount is None:
            raise ValueError("Give the amount on the pump’s bill.")
        if self.reading is None and not self.no_reading_because:
            raise ValueError("Give the meter reading, or say why there is none.")
        return self


class LookIn(CamelModel):
    outcome: Literal["EXPLAINED", "REPAIR", "RECOVER"]
    note: str = Field(min_length=5, max_length=500)


# ---- workers, safety gear and tools -----------------------------------------------------------------------------------

class WorkerIn(CamelModel):
    worker_no: str = Field(min_length=1, max_length=30, pattern=CODE)
    name: str = Field(min_length=3, max_length=150)
    kind: Optional[str] = None
    department: str
    ward_id: Optional[str] = None
    mobile: Optional[str] = Field(None, pattern=MOBILE)
    sizes: Optional[str] = Field(None, max_length=100)
    joined_on: datetime.date
    left_on: Optional[datetime.date] = None

    @model_validator(mode="after")
    def _days(self):
        if self.left_on and self.left_on < self.joined_on:
            raise ValueError("The last day is before the first.")
        return self


class GearLine(CamelModel):
    item: str
    quantity: Decimal = Quantity()


class GearIn(CamelModel):
    store: str
    lines: List[GearLine] = Field(min_length=1, max_length=20)
    early_because: Optional[str] = Field(None, min_length=5, max_length=300)
    client_key: Optional[str] = Field(None, max_length=60)


class ToolsIn(CamelModel):
    """Gives tools that lie in a store a number each. `serials`: the maker's numbers, as far as they are known."""
    stock_id: str
    how_many: int = Field(ge=1, le=100)
    serials: List[str] = Field(default_factory=list, max_length=100)
    price: Optional[Decimal] = Field(None, gt=0, max_digits=15, decimal_places=2)


class LendIn(CamelModel):
    worker: str
    due_on: Optional[datetime.date] = None
    job_ref: Optional[str] = Field(None, max_length=250)


class ToolBackIn(CamelModel):
    damaged: bool = False
    note: Optional[str] = Field(None, max_length=300)
    papers: List[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def _what(self):
        if self.damaged and len(self.note or "") < 5:
            raise ValueError("Say what is broken.")
        return self


class PapersIn(ReasonIn):
    papers: List[str] = Field(default_factory=list, max_length=5)


class RecoveredIn(CamelModel):
    how: Literal["PAY", "CASH", "WAIVED"]
    reference: str = Field(min_length=3, max_length=300)


# ---- counts -----------------------------------------------------------------------------------------------------------

class CountIn(CamelModel):
    """`YEARLY`: everything in the store. `CYCLE`: what is due. `SPOT`: what the officer chooses."""
    kind: Literal["YEARLY", "CYCLE", "SPOT"]
    store: str
    due_on: datetime.date
    counter: Optional[str] = None
    category: Optional[str] = None
    bin: Optional[str] = None
    items: List[str] = Field(default_factory=list, max_length=100)


class CountedIn(CamelModel):
    line_id: str
    counted: Decimal = Field(ge=0, max_digits=13, decimal_places=3)
    note: Optional[str] = Field(None, max_length=300)


class FoundIn(CamelModel):
    item: str
    bin: Optional[str] = None
    lot_no: Optional[str] = Field(None, max_length=40)
    expires_on: Optional[datetime.date] = None
    counted: Decimal = Quantity()
    note: Optional[str] = Field(None, max_length=300)


class AgainIn(CamelModel):
    line_ids: List[str] = Field(min_length=1, max_length=500)


class SettleLine(CamelModel):
    line_id: str
    reason: str = Field(min_length=5, max_length=500)


class SettleIn(CamelModel):
    lines: List[SettleLine] = Field(min_length=1, max_length=500)


# ---- disposal ---------------------------------------------------------------------------------------------------------

Way = Literal["AUCTION", "RECYCLER", "DESTROY"]


class DisposalLineIn(CamelModel):
    """One of: stock on a shelf, a tool with a number, or an asset in Finance's register."""
    stock_id: Optional[str] = None
    quantity: Optional[Decimal] = Field(None, gt=0, max_digits=13, decimal_places=3)
    tool_no: Optional[str] = None
    asset_id: Optional[str] = None
    reserve: Decimal = Field(Decimal(0), ge=0, max_digits=15, decimal_places=2)

    @model_validator(mode="after")
    def _one(self):
        if sum(1 for x in (self.stock_id, self.tool_no, self.asset_id) if x) != 1:
            raise ValueError("Each line is stock, a tool or an asset.")
        if self.stock_id and self.quantity is None:
            raise ValueError("Give the quantity.")
        return self


class DisposalIn(CamelModel):
    title: str = Field(min_length=5, max_length=200)
    why: Literal["SURPLUS", "WORN_OUT", "OBSOLETE", "SCRAP", "EXPIRED"]
    reason: str = Field(min_length=10, max_length=1000)
    way: Way
    lines: List[DisposalLineIn] = Field(min_length=1, max_length=100)
    papers: List[str] = Field(default_factory=list, max_length=5)


class ReserveIn(CamelModel):
    line_no: int = Field(ge=1)
    reserve: Decimal = Money()


class BoardIn(DecideIn):
    met_on: Optional[datetime.date] = None
    members: List[MemberIn] = Field(default_factory=list, max_length=15)
    way: Optional[Way] = None
    lines: List[ReserveIn] = Field(default_factory=list, max_length=100)
    papers: List[str] = Field(default_factory=list, max_length=5)


class SoldLine(CamelModel):
    line_no: int = Field(ge=1)
    amount: Decimal = Money()


class SoldIn(CamelModel):
    sale_ref: str = Field(min_length=2, max_length=80)
    sold_on: datetime.date
    buyer: str = Field(min_length=3, max_length=200)
    buyer_permit: Optional[str] = Field(None, max_length=80)
    permit_until: Optional[datetime.date] = None
    lines: List[SoldLine] = Field(min_length=1, max_length=100)
    papers: List[str] = Field(default_factory=list, max_length=5)


class LeftIn(CamelModel):
    left_on: datetime.date
    paid_ref: Optional[str] = Field(None, max_length=80)
    paid_on: Optional[datetime.date] = None
    vehicle_no: Optional[str] = Field(None, max_length=20)
    certificate_no: Optional[str] = Field(None, max_length=80)
    papers: List[str] = Field(default_factory=list, max_length=5)
