"""
Module 17 (INV) - Inventory and Stores: items, stores and shelves, what lies where, every movement, requests, issue slips, transfers and corrections
(SRS INV-FR-001, 002, 004, 008, 009, 010, 013). Buying is in inv_buy_models.py; expiry, fuel, gear, tools, counts and disposal in inv_care_models.py.

Every table is prefixed `inv_` and carries `tenant_id` (the city). What an item is worth is kept once for the whole city, on the item; where it lies is
kept shelf by shelf in inv_stock. Only app/api/v1/inv/ledger.py writes either, and it writes a movement each time.
"""
import uuid

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base

MONEY, QTY = Numeric(16, 2), Numeric(14, 3)


def _uuid() -> str:
    return str(uuid.uuid4())


def _pk():
    return Column(String(36), primary_key=True, default=_uuid)


def _tenant():
    return Column(String(50), nullable=False, index=True)


def _by():
    return Column(String(150), nullable=False)


def _at():
    return Column(DateTime, default=utcnow, nullable=False)


class InvCounter(Base):
    """Number series. Never reset, never reused."""
    __tablename__ = "inv_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(80), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class InvAuditLog(Base):
    """Who changed what, append-only."""
    __tablename__ = "inv_audit_log"
    __table_args__ = (Index("ix_inv_audit_entity", "tenant_id", "entity_type", "entity_id"),)

    id = _pk()
    tenant_id = _tenant()
    actor = _by()
    ip_address = Column(String(64), nullable=True)
    action = Column(String(40), nullable=False)
    entity_type = Column(String(40), nullable=False)
    entity_id = Column(String(64), nullable=True)
    old_json = Column(Text, nullable=True)
    new_json = Column(Text, nullable=True)
    created_at = _at()


class InvSetting(Base):
    """Versioned settings, each with the date it applies from."""
    __tablename__ = "inv_settings"
    __table_args__ = (Index("ix_inv_settings_key", "tenant_id", "key", "effective_from"),)

    id = _pk()
    tenant_id = _tenant()
    key = Column(String(80), nullable=False)
    value_json = Column(Text, nullable=False)
    effective_from = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    created_by = _by()
    created_at = _at()


class InvEvent(Base):
    """One line in a record's history."""
    __tablename__ = "inv_events"
    __table_args__ = (Index("ix_inv_event_ref", "tenant_id", "ref_type", "ref_no"),)

    id = _pk()
    tenant_id = _tenant()
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(60), nullable=False)
    text = Column(String(600), nullable=False)
    actor = _by()
    at = _at()


class InvPaper(Base):
    """A paper or photo filed against a record. Document Management will hold these once it is built (I-16)."""
    __tablename__ = "inv_papers"
    __table_args__ = (Index("ix_inv_paper_ref", "tenant_id", "ref_type", "ref_no"),)

    id = _pk()
    tenant_id = _tenant()
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(60), nullable=False)
    title = Column(String(200), nullable=False)
    file_ref = Column(String(60), nullable=False)
    added_by = _by()
    added_at = _at()


class InvItem(Base):
    """What the stores keep (INV-FR-001), its levels (INV-FR-003) and what all of it is worth (INV-FR-010)."""
    __tablename__ = "inv_items"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_inv_item_code"), Index("ix_inv_item_category", "tenant_id", "category"))

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    name_te = Column(String(200), nullable=True)
    unit = Column(String(20), nullable=False)
    category = Column(String(20), nullable=False)
    is_asset = Column(Boolean, nullable=False, default=False)  # kept and returned, not used up
    shelf_days = Column(Integer, nullable=True)  # None: it does not expire
    hazardous = Column(Boolean, nullable=False, default=False)
    care_note = Column(String(300), nullable=True)  # how to keep and handle it
    gem_category = Column(String(150), nullable=True)
    hsn = Column(String(8), nullable=True)
    need = Column(String(1), nullable=False, default="E")  # V vital, E essential, D desirable
    min_qty = Column(QTY, nullable=False, default=0)
    reorder_qty = Column(QTY, nullable=False, default=0)
    max_qty = Column(QTY, nullable=False, default=0)
    lead_days = Column(Integer, nullable=False, default=15)
    levels_on = Column(Date, nullable=True)  # when the levels were last worked out from use
    rate = Column(MONEY, nullable=False, default=0)  # the last price paid, with tax; estimates start from it
    gst_percent = Column(Numeric(5, 2), nullable=False, default=18)
    fin_item_id = Column(String(36), nullable=True)  # the same item in Finance's stock register
    is_active = Column(Boolean, nullable=False, default=True)
    held_qty = Column(QTY, nullable=False, default=0)  # everywhere in the city, on the way included
    held_value = Column(MONEY, nullable=False, default=0)
    last_move_at = Column(DateTime, nullable=True)
    created_by = _by()
    created_at = _at()


class InvLayer(Base):
    """What each receipt still holds, when the city values its stock first in, first out."""
    __tablename__ = "inv_layers"
    __table_args__ = (Index("ix_inv_layer_item", "tenant_id", "item_id", "number"),)

    id = _pk()
    tenant_id = _tenant()
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    number = Column(Integer, nullable=False)
    reference = Column(String(60), nullable=False)
    quantity = Column(QTY, nullable=False)
    value = Column(MONEY, nullable=False)
    at = _at()


class InvStore(Base):
    """A place stock is kept (INV-FR-002). A SITE store is the material lying at a work (INV-FR-008)."""
    __tablename__ = "inv_stores"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_inv_store_code"),)

    id = _pk()
    tenant_id = _tenant()
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    kind = Column(String(8), nullable=False)  # CENTRAL, ZONAL, WARD, SITE
    ward_id = Column(String(36), nullable=True)
    address = Column(String(300), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    keepers_json = Column(Text, nullable=False, default="[]")  # sign-in names of its storekeepers
    phone = Column(String(15), nullable=True)
    job_ref = Column(String(60), nullable=True)  # the work a SITE store serves
    is_active = Column(Boolean, nullable=False, default=True)
    created_by = _by()
    created_at = _at()


class InvBin(Base):
    """A shelf, rack or yard inside a store."""
    __tablename__ = "inv_bins"
    __table_args__ = (UniqueConstraint("store_id", "code", name="uq_inv_bin_code"),)

    id = _pk()
    tenant_id = _tenant()
    store_id = Column(String(36), ForeignKey("inv_stores.id"), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(120), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)


class InvStock(Base):
    """How much of an item lies on one shelf, lot by lot. `state` LOCKED: expired, damaged or waiting for a decision, never given out."""
    __tablename__ = "inv_stock"
    __table_args__ = (UniqueConstraint("store_id", "item_id", "bin_id", "lot_no", "state", name="uq_inv_stock_place"), Index("ix_inv_stock_item", "tenant_id", "item_id"),
                      Index("ix_inv_stock_expiry", "tenant_id", "expires_on"))

    id = _pk()
    tenant_id = _tenant()
    store_id = Column(String(36), ForeignKey("inv_stores.id"), nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    bin_id = Column(String(36), nullable=False, default="")  # empty: no shelf given
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    state = Column(String(6), nullable=False, default="GOOD")  # GOOD, LOCKED
    locked_for = Column(String(200), nullable=True)
    quantity = Column(QTY, nullable=False, default=0)
    since = Column(Date, nullable=False)  # the oldest of it: given out first when nothing expires


class InvHold(Base):
    """Stock kept aside in a store for one line of a request."""
    __tablename__ = "inv_holds"
    __table_args__ = (UniqueConstraint("line_id", "store_id", name="uq_inv_hold"), Index("ix_inv_hold_item", "tenant_id", "item_id", "store_id"))

    id = _pk()
    tenant_id = _tenant()
    request_no = Column(String(40), nullable=False)
    line_id = Column(String(36), ForeignKey("inv_request_lines.id"), nullable=False)
    item_id = Column(String(36), nullable=False)
    store_id = Column(String(36), nullable=False)
    quantity = Column(QTY, nullable=False)
    held_at = _at()


class InvMove(Base):
    """Every movement, in the order made. `value` changes what the city's stock is worth; moving between shelves or stores changes nothing."""
    __tablename__ = "inv_moves"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_inv_move_no"), Index("ix_inv_move_item", "tenant_id", "item_id", "number"),
                      Index("ix_inv_move_ref", "tenant_id", "ref_type", "ref_no"), Index("ix_inv_move_day", "tenant_id", "moved_on"))

    id = _pk()
    tenant_id = _tenant()
    number = Column(Integer, nullable=False)
    moved_on = Column(Date, nullable=False)
    kind = Column(String(10), nullable=False)  # OPENING, RECEIPT, ISSUE, RETURN, SENT, ARRIVED, CORRECTION, DISPOSAL, SHELF, LOCK
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    store_id = Column(String(36), nullable=True)  # None: on the way between stores
    bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    quantity = Column(QTY, nullable=False)  # signed: into the store is positive
    value = Column(MONEY, nullable=False, default=0)  # signed the same way
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(60), nullable=False)
    department = Column(String(20), nullable=True)
    function_code = Column(String(20), nullable=True)
    job_type = Column(String(20), nullable=True)
    job_ref = Column(String(60), nullable=True)
    note = Column(String(300), nullable=True)
    fin_move_id = Column(String(36), nullable=True)
    created_by = _by()
    created_at = _at()


class InvRequest(Base):
    """Material asked for by a department for a job (INV-FR-004)."""
    __tablename__ = "inv_requests"
    __table_args__ = (UniqueConstraint("tenant_id", "request_no", name="uq_inv_request_no"), Index("ix_inv_request_state", "tenant_id", "state"),
                      Index("ix_inv_request_job", "tenant_id", "job_type", "job_ref"))

    id = _pk()
    tenant_id = _tenant()
    request_no = Column(String(40), nullable=False)
    department = Column(String(20), nullable=False)
    job_type = Column(String(20), nullable=False)  # WATER_COMPLAINT, WORK, VEHICLE, OFFICE, OTHER
    job_ref = Column(String(60), nullable=True)
    job_title = Column(String(250), nullable=False)
    ward_id = Column(String(36), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    needed_by = Column(Date, nullable=False)
    urgent = Column(Boolean, nullable=False, default=False)
    store_id = Column(String(36), nullable=True)  # where it is given from
    state = Column(String(10), nullable=False, default="ASKED")  # ASKED, READY, PART, WAITING, GIVEN, REFUSED, CANCELLED
    needs = Column(String(12), nullable=False, default="DEPARTMENT")  # who decides: DEPARTMENT, COMMISSIONER
    est_value = Column(MONEY, nullable=False, default=0)
    due_on = Column(Date, nullable=False)  # the decision is due
    asked_by = _by()
    asked_at = _at()
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decide_note = Column(String(500), nullable=True)
    ready_at = Column(DateTime, nullable=True)
    closed_at = Column(DateTime, nullable=True)
    client_key = Column(String(60), nullable=True, index=True)  # the same tap sent twice is one request


class InvRequestLine(Base):
    __tablename__ = "inv_request_lines"

    id = _pk()
    tenant_id = _tenant()
    request_id = Column(String(36), ForeignKey("inv_requests.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False, index=True)
    asked = Column(QTY, nullable=False)
    approved = Column(QTY, nullable=False, default=0)
    given = Column(QTY, nullable=False, default=0)
    to_buy = Column(QTY, nullable=False, default=0)  # no store has it: it waits for a purchase
    purchase_no = Column(String(40), nullable=True)


class InvSlip(Base):
    """An issue slip: what one person took from one store (INV-FR-008)."""
    __tablename__ = "inv_slips"
    __table_args__ = (UniqueConstraint("tenant_id", "slip_no", name="uq_inv_slip_no"), Index("ix_inv_slip_job", "tenant_id", "job_type", "job_ref"))

    id = _pk()
    tenant_id = _tenant()
    slip_no = Column(String(40), nullable=False)
    request_no = Column(String(40), nullable=True, index=True)
    store_id = Column(String(36), nullable=False, index=True)
    department = Column(String(20), nullable=False)
    job_type = Column(String(20), nullable=False)
    job_ref = Column(String(60), nullable=True)
    job_title = Column(String(250), nullable=False)
    given_to = Column(String(150), nullable=False)
    given_username = Column(String(150), nullable=True, index=True)
    mobile = Column(String(15), nullable=True)
    given_by = _by()
    given_on = Column(Date, nullable=False)
    given_at = _at()
    client_key = Column(String(60), nullable=True, index=True)


class InvSlipLine(Base):
    """What was given, used and brought back. What is left of `quantity` still lies with the job."""
    __tablename__ = "inv_slip_lines"

    id = _pk()
    tenant_id = _tenant()
    slip_id = Column(String(36), ForeignKey("inv_slips.id"), nullable=False, index=True)
    request_line_id = Column(String(36), nullable=True, index=True)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False, index=True)
    bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    quantity = Column(QTY, nullable=False)
    value = Column(MONEY, nullable=False)
    used = Column(QTY, nullable=False, default=0)
    returned = Column(QTY, nullable=False, default=0)
    returned_value = Column(MONEY, nullable=False, default=0)
    settled_at = Column(DateTime, nullable=True)  # nothing of it is left with the job
    job_row_id = Column(String(36), nullable=True, index=True)  # its line in the material list of the job's own module


class InvTransfer(Base):
    """Stock sent from one store to another (INV-FR-009)."""
    __tablename__ = "inv_transfers"
    __table_args__ = (UniqueConstraint("tenant_id", "transfer_no", name="uq_inv_transfer_no"), Index("ix_inv_transfer_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    transfer_no = Column(String(40), nullable=False)
    from_store_id = Column(String(36), nullable=False)
    to_store_id = Column(String(36), nullable=False)
    state = Column(String(9), nullable=False, default="SENT")  # SENT, SHORT, RECEIVED, CANCELLED
    reason = Column(String(300), nullable=False)
    carried_by = Column(String(150), nullable=True)
    vehicle_no = Column(String(20), nullable=True)
    sent_by = _by()
    sent_at = _at()
    due_on = Column(Date, nullable=False)
    received_by = Column(String(150), nullable=True)
    received_at = Column(DateTime, nullable=True)


class InvTransferLine(Base):
    __tablename__ = "inv_transfer_lines"

    id = _pk()
    tenant_id = _tenant()
    transfer_id = Column(String(36), ForeignKey("inv_transfers.id"), nullable=False, index=True)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False, index=True)
    from_bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    sent = Column(QTY, nullable=False)
    received = Column(QTY, nullable=False, default=0)
    lost = Column(QTY, nullable=False, default=0)  # written off with approval
    note = Column(String(300), nullable=True)


class InvCorrection(Base):
    """A change to the recorded stock that somebody else has to approve: a count's difference, a loss on the way, damage or expiry (INV-FR-013)."""
    __tablename__ = "inv_corrections"
    __table_args__ = (UniqueConstraint("tenant_id", "correction_no", name="uq_inv_correction_no"), Index("ix_inv_correction_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    correction_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)  # COUNT, TRANSIT, DAMAGED, EXPIRED, LOST
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    store_id = Column(String(36), nullable=True)
    bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    from_state = Column(String(6), nullable=False, default="GOOD")
    quantity = Column(QTY, nullable=False)  # signed
    est_value = Column(MONEY, nullable=False, default=0)
    reason = Column(String(500), nullable=False)
    ref_type = Column(String(12), nullable=True)  # the count or transfer it came from
    ref_no = Column(String(60), nullable=True)
    line_id = Column(String(36), nullable=True)
    needs = Column(String(12), nullable=False)  # OFFICER, COMMISSIONER
    state = Column(String(9), nullable=False, default="ASKED")  # ASKED, APPROVED, REFUSED
    asked_by = _by()
    asked_at = _at()
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decide_note = Column(String(500), nullable=True)
    value = Column(MONEY, nullable=True)  # what it came to when approved


class InvMessage(Base):
    """A message to a supplier or a member of staff, kept by the stand-in sender until an SMS gateway is connected."""
    __tablename__ = "inv_messages"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key", name="uq_inv_message_once"),)

    id = _pk()
    tenant_id = _tenant()
    recipient = Column(String(150), nullable=True)
    message = Column(Text, nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(60), nullable=False)
    status = Column(String(20), nullable=False)
    dedupe_key = Column(String(150), nullable=True)
    created_at = _at()
