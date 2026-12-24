"""
Module 13 (TPL) - what planning leaves on the ground: a layout's plots, road widening and the plots it takes, transferable development rights, places for
hoardings, street names and door numbers, removal drives and seized goods (SRS TPL-FR-005, 007 to 010, 014, 015, 017, 020).
"""
from sqlalchemy import JSON, Boolean, Column, Date, DateTime, Float, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base
from app.db.tpl_models import _uuid

MONEY = Numeric(14, 2)
SQM = Numeric(12, 2)


class TplPlot(Base):
    """A piece of a layout or of a split or joined plot: a PLOT to sell, or OPEN_SPACE, AMENITY, ROAD or UTILITY that goes to the city."""
    __tablename__ = "tpl_plots"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", "plot_no", name="uq_tpl_plot"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    case_no = Column(String(40), nullable=False, index=True)
    plot_no = Column(String(20), nullable=False)
    kind = Column(String(12), nullable=False, default="PLOT")
    area_sqm = Column(SQM, nullable=False)
    width_m = Column(Float, nullable=True)  # a road's width, or a plot's side on the road
    geometry = Column(JSON, nullable=True)
    mortgaged = Column(Boolean, nullable=False, default=False)
    released_on = Column(Date, nullable=True)
    deed_no = Column(String(80), nullable=True)    # open spaces and roads given to the city
    deed_on = Column(Date, nullable=True)
    sent_at = Column(DateTime, nullable=True)      # to Property Tax
    upin = Column(String(30), nullable=True)       # the property opened for it


class TplHandoff(Base):
    """Something sent to another module, kept so that it is sent once and its answer has a place (I-37, I-28, I-38)."""
    __tablename__ = "tpl_handoffs"
    __table_args__ = (UniqueConstraint("tenant_id", "module", "kind", "ref_no", name="uq_tpl_handoff"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    module = Column(String(5), nullable=False)   # PTX, WTR, BPM, UCH, ENG, PRK, MPM, LGL
    kind = Column(String(12), nullable=False)    # PLOTS, SPLIT, MERGE, TOWER, DOOR, SETBACK, OPEN_SPACE, LEGAL
    ref_no = Column(String(60), nullable=False)
    case_no = Column(String(40), nullable=True, index=True)
    title = Column(String(300), nullable=False)
    ward_id = Column(String(36), nullable=True)
    details_json = Column(Text, nullable=False, default="{}")
    state = Column(String(8), nullable=False, default="SENT", index=True)  # SENT, DONE, WAITING (the module does not exist yet)
    result = Column(Text, nullable=True)
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplRoadWork(Base):
    """A road to be widened: DRAFT, NOTIFIED (owners told), TAKING (land being given), DONE or DROPPED."""
    __tablename__ = "tpl_road_works"
    __table_args__ = (UniqueConstraint("tenant_id", "work_no", name="uq_tpl_road_work"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    work_no = Column(String(40), nullable=False)
    name = Column(String(200), nullable=False)
    road_key = Column(String(120), nullable=True)
    ward_id = Column(String(36), nullable=True)
    width_m = Column(Float, nullable=True)
    planned_width_m = Column(Float, nullable=False)
    geometry = Column(JSON, nullable=False)
    is_approximate = Column(Boolean, nullable=False, default=True)
    reason = Column(Text, nullable=False)
    state = Column(String(10), nullable=False, default="DRAFT", index=True)
    approved_by = Column(String(150), nullable=True)
    approved_on = Column(Date, nullable=True)
    resolution_no = Column(String(80), nullable=True)
    objections_until = Column(Date, nullable=True)
    closed_on = Column(Date, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplTaking(Base):
    """One plot a widened road takes land from, and what its owner gets for it."""
    __tablename__ = "tpl_takings"
    __table_args__ = (UniqueConstraint("tenant_id", "taking_no", name="uq_tpl_taking"), Index("ix_tpl_taking_work", "tenant_id", "work_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    taking_no = Column(String(40), nullable=False)
    work_no = Column(String(40), nullable=False)
    property_id = Column(String(36), nullable=True, index=True)
    upin = Column(String(30), nullable=True)
    owner = Column(String(200), nullable=True)
    mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)
    address = Column(String(400), nullable=True)
    ward_id = Column(String(36), nullable=True)
    plot_sqm = Column(SQM, nullable=True)
    area_sqm = Column(SQM, nullable=False)       # to be given up, from the map
    given_sqm = Column(SQM, nullable=True)       # as measured in the deed
    building_hit = Column(Boolean, nullable=False, default=False)
    geometry = Column(JSON, nullable=True)       # the part taken
    is_approximate = Column(Boolean, nullable=False, default=True)
    state = Column(String(10), nullable=False, default="LISTED", index=True)  # LISTED, TOLD, CHOSEN, GIVEN, LEFT_OUT
    choice = Column(String(6), nullable=True)    # TDR, MONEY
    choice_at = Column(DateTime, nullable=True)
    amount = Column(MONEY, nullable=True)        # money instead of rights
    deed_no = Column(String(80), nullable=True)
    deed_on = Column(Date, nullable=True)
    tdr_no = Column(String(40), nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplTdr(Base):
    """
    A certificate of transferable development rights. `left_sqm` is only ever changed together with a row of the ledger, and by a statement that refuses to
    take more than is left, so two people using one certificate at the same moment cannot both succeed.
    """
    __tablename__ = "tpl_tdrs"
    __table_args__ = (UniqueConstraint("tenant_id", "tdr_no", name="uq_tpl_tdr_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    tdr_no = Column(String(40), nullable=False)
    holder = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)
    why = Column(String(12), nullable=False)       # ROAD, HERITAGE, WATER, AMENITY, TRANSFER
    from_no = Column(String(40), nullable=True, index=True)  # the surrender, or the certificate it was bought from
    ward_id = Column(String(36), nullable=True)
    land_sqm = Column(SQM, nullable=False)         # land given up
    rights_sqm = Column(SQM, nullable=False)       # built-up area it earns
    left_sqm = Column(SQM, nullable=False)
    land_value = Column(MONEY, nullable=True)      # per sq m, when it is used against charges
    state = Column(String(8), nullable=False, default="PROPOSED", index=True)  # PROPOSED, ACTIVE, USED, STOPPED, REFUSED
    code = Column(String(20), nullable=True)
    proposed_by = Column(String(150), nullable=False)
    issued_by = Column(String(150), nullable=True)
    issued_on = Column(Date, nullable=True)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplTdrEntry(Base):
    """The rights ledger: every row is an issue (+), a transfer out (-), a use (-) or a use given back (+). Never changed."""
    __tablename__ = "tpl_tdr_entries"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    tdr_no = Column(String(40), nullable=False, index=True)
    kind = Column(String(8), nullable=False)       # ISSUE, OUT, USE, BACK
    sqm = Column(SQM, nullable=False)
    other_no = Column(String(40), nullable=True)   # the new certificate, or the application it was used on
    module = Column(String(5), nullable=True)
    stage = Column(String(10), nullable=True)      # PERMISSION or OCCUPANCY
    text = Column(Text, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplSite(Base):
    """A place where an advertisement may stand. It is taken while a permission on it is in force."""
    __tablename__ = "tpl_sites"
    __table_args__ = (UniqueConstraint("tenant_id", "site_no", name="uq_tpl_site_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    site_no = Column(String(40), nullable=False)
    name = Column(String(200), nullable=False)
    kind = Column(String(12), nullable=False)      # a kind of advertisement in the settings
    zone = Column(String(10), nullable=False)      # sets its rate
    ward_id = Column(String(36), nullable=True, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    max_sqm = Column(Float, nullable=False)
    on_private_land = Column(Boolean, nullable=False, default=False)
    is_open = Column(Boolean, nullable=False, default=True)
    note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplStreet(Base):
    """A street's name by Council resolution, and the rule its doors are numbered by."""
    __tablename__ = "tpl_streets"
    __table_args__ = (UniqueConstraint("tenant_id", "street_no", name="uq_tpl_street_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    street_no = Column(String(40), nullable=False)
    name = Column(String(150), nullable=False)
    name_te = Column(String(150), nullable=True)
    old_name = Column(String(150), nullable=True)
    road_key = Column(String(120), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    geometry = Column(JSON, nullable=False)
    is_approximate = Column(Boolean, nullable=False, default=True)
    prefix = Column(String(20), nullable=True)     # what every door number on it begins with
    reason = Column(Text, nullable=False)
    state = Column(String(8), nullable=False, default="PROPOSED", index=True)  # PROPOSED, NAMED, REFUSED
    resolution_no = Column(String(80), nullable=True)
    resolution_on = Column(Date, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplDoor(Base):
    """A door number and the property or flat it belongs to. The old number stays findable."""
    __tablename__ = "tpl_doors"
    __table_args__ = (UniqueConstraint("tenant_id", "door_no", name="uq_tpl_door_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    door_no = Column(String(60), nullable=False)
    street_no = Column(String(40), nullable=False, index=True)
    property_id = Column(String(36), nullable=True, index=True)
    upin = Column(String(30), nullable=True)
    unit_code = Column(String(60), nullable=True)
    old_door_no = Column(String(60), nullable=True)
    along_m = Column(Integer, nullable=False)
    side = Column(String(5), nullable=False)       # LEFT, RIGHT
    given_by = Column(String(150), nullable=False)
    given_at = Column(DateTime, default=utcnow, nullable=False)


class TplDrive(Base):
    """A removal drive: a day, a place, the police told, and the cases it clears."""
    __tablename__ = "tpl_drives"
    __table_args__ = (UniqueConstraint("tenant_id", "drive_no", name="uq_tpl_drive_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    drive_no = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    ward_id = Column(String(36), nullable=True, index=True)
    planned_on = Column(Date, nullable=False)
    police_note = Column(String(300), nullable=True)
    team = Column(String(300), nullable=True)
    cases_json = Column(Text, nullable=False, default="[]")
    state = Column(String(10), nullable=False, default="PLANNED", index=True)  # PLANNED, DONE, CALLED_OFF
    note = Column(Text, nullable=True)
    photos_json = Column(Text, nullable=False, default="[]")
    cost = Column(MONEY, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TplGoods(Base):
    """Things taken away in a drive: listed on the spot, given back on payment or disposed of after the time the law gives."""
    __tablename__ = "tpl_goods"
    __table_args__ = (UniqueConstraint("tenant_id", "goods_no", name="uq_tpl_goods_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    goods_no = Column(String(40), nullable=False)
    case_no = Column(String(40), nullable=False, index=True)
    item = Column(String(200), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    photo_ref = Column(String(60), nullable=True)
    kept_at = Column(String(150), nullable=False)
    taken_on = Column(Date, nullable=False)
    keep_until = Column(Date, nullable=False)
    state = Column(String(8), nullable=False, default="KEPT", index=True)  # KEPT, RETURNED, DISPOSED
    done_on = Column(Date, nullable=True)
    note = Column(Text, nullable=True)
