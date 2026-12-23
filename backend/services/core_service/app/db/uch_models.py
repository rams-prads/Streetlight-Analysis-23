"""
Module 6 (UCH) - User Charges: who pays the solid waste charge and how much, bills and money (SRS UCH-FR-001 to 016, 020, 021).

Every table is prefixed `uch_` and carries `tenant_id` (the city). Everything that can be owed is a pair (`ref_type`, `ref_no`):
a user's account, a fine, a pickup, a booking, a parking pass or a road permit. The ledger, receipts, notices, papers and
recovery cases all use that pair, so one payment counter, one day-end closing and one posting to Finance serve them all.
Bookings, parking and road events are in uch_place_models.py.
"""
import uuid

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


MONEY = Numeric(14, 2)
QTY = Numeric(12, 2)


class UchCounter(Base):
    """Number series (users, bills, receipts). Never reset, never reused."""
    __tablename__ = "uch_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(80), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class UchAuditLog(Base):
    """Who changed what, append-only."""
    __tablename__ = "uch_audit_log"
    __table_args__ = (Index("ix_uch_audit_entity", "tenant_id", "entity_type", "entity_id"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    actor = Column(String(150), nullable=False)
    ip_address = Column(String(64), nullable=True)
    action = Column(String(40), nullable=False)
    entity_type = Column(String(40), nullable=False)
    entity_id = Column(String(64), nullable=True)
    old_json = Column(Text, nullable=True)
    new_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchSetting(Base):
    """Versioned settings, each with the date it applies from."""
    __tablename__ = "uch_settings"
    __table_args__ = (Index("ix_uch_settings_key", "tenant_id", "key", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    key = Column(String(80), nullable=False)
    value_json = Column(Text, nullable=False)
    effective_from = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchEvent(Base):
    """The history of anything with a number here, in plain words. `is_public`: the person it belongs to may read it."""
    __tablename__ = "uch_events"
    __table_args__ = (Index("ix_uch_events_ref", "tenant_id", "ref_type", "ref_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    text = Column(Text, nullable=False)
    is_public = Column(Boolean, nullable=False, default=True)
    actor = Column(String(150), nullable=False)
    at = Column(DateTime, default=utcnow, nullable=False)


class UchPaper(Base):
    """A document or photo filed against a record. Kept here until Document Management takes them (I-16)."""
    __tablename__ = "uch_papers"
    __table_args__ = (Index("ix_uch_papers_ref", "tenant_id", "ref_type", "ref_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    kind = Column(String(20), nullable=False)  # APPLICATION, NOC, PERMIT, AGREEMENT, SITE_PHOTO, INSPECTION, PROOF
    title = Column(String(160), nullable=False)
    file_ref = Column(String(60), nullable=False, index=True)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


class UchMessage(Base):
    """Messages sent through the stand-in SMS sender, once per `dedupe_key`."""
    __tablename__ = "uch_messages"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key", name="uq_uch_message_once"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    recipient = Column(String(20), nullable=True)
    template = Column(String(40), nullable=False)
    message_en = Column(Text, nullable=False)
    message_te = Column(Text, nullable=False)
    ref_type = Column(String(12), nullable=True)
    ref_no = Column(String(40), nullable=True, index=True)
    dedupe_key = Column(String(120), nullable=True)
    status = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Kinds of user and their rates (UCH-FR-003, 004)
# ------------------------------------------------------------------------------------------------

class UchCategory(Base):
    """`grp`: HOME, SHOP, STAY, INSTITUTION, INDUSTRY, VENDOR. `measure`: what the rate counts - NONE, AREA, BED, ROOM, KG."""
    __tablename__ = "uch_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_uch_category"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    name_en = Column(String(120), nullable=False)
    name_te = Column(String(160), nullable=False)
    grp = Column(String(12), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)


class UchRate(Base):
    """
    One category's charge a month from a date, set by a council resolution. `basis`: FLAT, SLAB (a fixed amount for the size
    step), AREA (per 100 sq ft), BED, ROOM or KG (a kg a day, for the month). PROPOSED by one person, APPROVED or REFUSED by another.
    """
    __tablename__ = "uch_rates"
    __table_args__ = (Index("ix_uch_rates_find", "tenant_id", "category_code", "status", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    category_code = Column(String(30), nullable=False)
    basis = Column(String(6), nullable=False)
    amount = Column(MONEY, nullable=False, default=0)
    slab_by = Column(String(5), nullable=True)  # AREA, BED, ROOM or KG
    slabs_json = Column(Text, nullable=False, default="[]")  # [{"upTo": 200, "amount": "100.00"}, {"upTo": null, "amount": "500.00"}]
    minimum = Column(MONEY, nullable=False, default=0)
    resolution_no = Column(String(80), nullable=False)
    effective_from = Column(Date, nullable=False)
    status = Column(String(10), nullable=False, default="PROPOSED")
    proposed_by = Column(String(150), nullable=False)
    proposed_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)


# ------------------------------------------------------------------------------------------------
# Users (UCH-FR-001, 002, 015, 016, 021)
# ------------------------------------------------------------------------------------------------

class UchUser(Base):
    """
    Somebody billed for a service. `source`: PROPERTY (a unit in Property Tax), TRADE (a licensed trade), VENDOR (a certified street
    vendor or a food truck) or OFFICE (added by an officer); `source_id` is that record. Nobody applies: the first three are made from the registers.
    """
    __tablename__ = "uch_users"
    __table_args__ = (UniqueConstraint("tenant_id", "user_no", name="uq_uch_user_no"), UniqueConstraint("tenant_id", "source", "source_id", name="uq_uch_user_source"),
                      Index("ix_uch_user_ward", "tenant_id", "ward_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    user_no = Column(String(30), nullable=False)
    source = Column(String(10), nullable=False, index=True)
    source_id = Column(String(36), nullable=False)
    source_no = Column(String(40), nullable=True, index=True)  # property number, licence number, certificate of vending
    property_id = Column(String(36), nullable=True, index=True)
    upin = Column(String(30), nullable=True, index=True)
    licence_no = Column(String(40), nullable=True, index=True)
    name = Column(String(200), nullable=False, index=True)
    mobile = Column(String(15), nullable=True, index=True)
    address = Column(Text, nullable=False)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    category_code = Column(String(30), nullable=False, index=True)
    category_by = Column(String(8), nullable=False, default="SYSTEM")  # SYSTEM or OFFICER: an officer's choice is not undone by the next run
    area_sqft = Column(QTY, nullable=True)
    beds = Column(Integer, nullable=True)
    rooms = Column(Integer, nullable=True)
    kg_per_day = Column(QTY, nullable=True)
    cycle = Column(String(10), nullable=False, default="MONTHLY")  # MONTHLY, QUARTERLY, YEARLY, DAILY (time-shared markets)
    start_on = Column(Date, nullable=False)
    billed_to = Column(Date, nullable=True)
    status = Column(String(8), nullable=False, default="ACTIVE")  # ACTIVE, CLOSED
    closed_on = Column(Date, nullable=True)
    close_reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class UchUserLink(Base):
    """An account a signed-in person has proved is theirs with its number and mobile."""
    __tablename__ = "uch_user_links"
    __table_args__ = (UniqueConstraint("tenant_id", "username", "user_id", name="uq_uch_user_link"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    username = Column(String(150), nullable=False, index=True)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=False)
    linked_at = Column(DateTime, default=utcnow, nullable=False)


class UchWaste(Base):
    """
    What a big generator or an industry makes and does with it. `is_bulk`: above the city's threshold, or found so. `processing`: NONE,
    PART or FULL on site. Hazardous waste is only recorded: an authorised operator takes it, never the city.
    """
    __tablename__ = "uch_waste"

    user_id = Column(String(36), ForeignKey("uch_users.id"), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    is_bulk = Column(Boolean, nullable=False, default=False, index=True)
    state = Column(String(12), nullable=False, default="REGISTERED")  # FOUND, REGISTERED, NOT_BULK
    found_why = Column(String(200), nullable=True)
    register_by = Column(Date, nullable=True)
    daily_kg = Column(QTY, nullable=False, default=0)
    processing = Column(String(5), nullable=False, default="NONE")
    processed_kg = Column(QTY, nullable=False, default=0)
    method = Column(String(160), nullable=True)
    segregates = Column(Boolean, nullable=False, default=False)
    check_by = Column(Date, nullable=True)
    checked_on = Column(Date, nullable=True)
    complies = Column(Boolean, nullable=True)
    check_note = Column(Text, nullable=True)
    waste_kind = Column(String(80), nullable=True)  # what non-hazardous industrial waste it is
    is_hazardous = Column(Boolean, nullable=False, default=False)
    authorisation_no = Column(String(80), nullable=True)
    authorised_to = Column(Date, nullable=True)
    operator = Column(String(160), nullable=True)
    updated_by = Column(String(150), nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class UchMismatch(Base):
    """What an owner declared differs from their licence or a survey (UCH-FR-015): an inspector looks."""
    __tablename__ = "uch_mismatches"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "kind", "found_ref", name="uq_uch_mismatch"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    kind = Column(String(12), nullable=False)  # LICENCE, LISTING, UNDECLARED
    found_ref = Column(String(120), nullable=False)
    declared = Column(String(160), nullable=False)
    found = Column(String(200), nullable=False)
    state = Column(String(8), nullable=False, default="OPEN", index=True)  # OPEN, SETTLED
    outcome = Column(Text, nullable=True)
    settled_by = Column(String(150), nullable=True)
    settled_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Service, bills and money (UCH-FR-005 to 008, 014)
# ------------------------------------------------------------------------------------------------

class UchMissedDay(Base):
    """A day waste was not collected from a ward (`user_id` empty) or one user (I-06). By hand or a file until Solid Waste sends it."""
    __tablename__ = "uch_missed_days"
    __table_args__ = (Index("ix_uch_missed_find", "tenant_id", "ward_id", "missed_on"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False)
    ward_id = Column(String(36), nullable=False)
    user_id = Column(String(36), nullable=True, index=True)
    missed_on = Column(Date, nullable=False)
    reason = Column(String(200), nullable=False)
    source = Column(String(6), nullable=False, default="OFFICE")  # OFFICE, FILE, SWM
    recorded_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchBill(Base):
    """One period's bill. `current` after the missed-day rebate and any concession; arrears and penalty as they stood when it was raised."""
    __tablename__ = "uch_bills"
    __table_args__ = (UniqueConstraint("tenant_id", "bill_no", name="uq_uch_bill_no"), UniqueConstraint("user_id", "period_from", name="uq_uch_bill_period"),
                      Index("ix_uch_bill_due", "tenant_id", "due_date"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    bill_no = Column(String(40), nullable=False)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=False, index=True)
    period_from = Column(Date, nullable=False)
    period_to = Column(Date, nullable=False)
    category_code = Column(String(30), nullable=False)
    working = Column(String(240), nullable=False)  # "Hostel, 24 beds at 25.00 a month"
    gross = Column(MONEY, nullable=False)
    missed_days = Column(Integer, nullable=False, default=0)
    rebate = Column(MONEY, nullable=False, default=0)
    concession = Column(MONEY, nullable=False, default=0)
    gst = Column(MONEY, nullable=False, default=0)
    current = Column(MONEY, nullable=False)
    arrears = Column(MONEY, nullable=False, default=0)
    penalty = Column(MONEY, nullable=False, default=0)
    advance = Column(MONEY, nullable=False, default=0)
    total = Column(MONEY, nullable=False)
    due_date = Column(Date, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchLedger(Base):
    """
    The money ledger, in the shape Finance posts from every module (I-09). `amount` is signed: a charge raises what is owed, a payment lowers it.
    Rows are never changed or deleted. `bucket`: CURRENT, ARREAR, PENALTY, FEE (one-time charges), ADVANCE, DEPOSIT (held, a negative balance).
    """
    __tablename__ = "uch_ledger"
    __table_args__ = (Index("ix_uch_ledger_date", "tenant_id", "entry_date"), Index("ix_uch_ledger_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=True, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    entry_date = Column(Date, nullable=False)
    txn_type = Column(String(25), nullable=False, index=True)
    component = Column(String(30), nullable=False)
    bucket = Column(String(10), nullable=False)
    account_head = Column(String(40), nullable=False, index=True)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=True)
    reference_no = Column(String(60), nullable=True)
    receipt_id = Column(String(36), nullable=True, index=True)
    is_reversal = Column(Boolean, default=False, nullable=False)
    reversal_of_id = Column(String(36), nullable=True)
    narration = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchReceipt(Base):
    """A receipt for every payment. Never edited; a mistake is undone by a reversal."""
    __tablename__ = "uch_receipts"
    __table_args__ = (UniqueConstraint("tenant_id", "receipt_no", name="uq_uch_receipt_no"), UniqueConstraint("tenant_id", "idempotency_key", name="uq_uch_receipt_idem"),
                      Index("ix_uch_receipt_ref", "tenant_id", "ref_type", "ref_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    receipt_no = Column(String(40), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=True, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=False)  # CASH, UPI, CARD, CHEQUE, DD, FASTAG, ONLINE, BBPS
    channel = Column(String(20), nullable=False)       # COUNTER, FIELD, PORTAL
    instrument_no = Column(String(60), nullable=True)
    instrument_bank = Column(String(120), nullable=True)
    instrument_date = Column(Date, nullable=True)
    gateway_txn_id = Column(String(80), nullable=True, index=True)
    idempotency_key = Column(String(80), nullable=False)
    payer_name = Column(String(200), nullable=True)
    payer_mobile = Column(String(15), nullable=True)
    allocation_json = Column(Text, nullable=False, default="{}")
    status = Column(String(15), nullable=False, default="VALID", index=True)  # VALID, CANCELLED, BOUNCED
    status_reason = Column(Text, nullable=True)
    verification_code = Column(String(20), nullable=False)
    day_close_id = Column(String(36), nullable=True, index=True)
    collected_by = Column(String(150), nullable=False, index=True)
    receipt_date = Column(Date, nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchPayOrder(Base):
    """An online payment, from the moment it is started until the gateway answers. The gateway is a stand-in here."""
    __tablename__ = "uch_pay_orders"

    order_id = Column(String(40), primary_key=True)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False)
    amount = Column(MONEY, nullable=False)
    status = Column(String(10), nullable=False, default="STARTED")  # STARTED, PAID, FAILED
    gateway_txn_id = Column(String(80), nullable=True)
    receipt_id = Column(String(36), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    done_at = Column(DateTime, nullable=True)


class UchDayClose(Base):
    """One collector's money for one day, counted by them and checked by the cashier."""
    __tablename__ = "uch_day_closes"
    __table_args__ = (UniqueConstraint("tenant_id", "collector", "close_date", name="uq_uch_day_close"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    collector = Column(String(150), nullable=False)
    close_date = Column(Date, nullable=False)
    receipt_count = Column(Integer, nullable=False)
    system_cash = Column(MONEY, nullable=False)
    system_non_cash = Column(MONEY, nullable=False)
    declared_cash = Column(MONEY, nullable=False)
    received_cash = Column(MONEY, nullable=True)
    variance = Column(MONEY, nullable=True)
    status = Column(String(15), nullable=False, default="SUBMITTED")  # SUBMITTED, VERIFIED
    verified_by = Column(String(150), nullable=True)
    verified_at = Column(DateTime, nullable=True)
    remark = Column(Text, nullable=True)
    remittance_id = Column(String(36), nullable=True, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class UchRemittance(Base):
    """Cash and cheques from checked closings, banked and confirmed against the bank credit. Finance prepares and confirms it."""
    __tablename__ = "uch_remittances"
    __table_args__ = (UniqueConstraint("tenant_id", "challan_no", name="uq_uch_remit_challan"), UniqueConstraint("tenant_id", "remittance_no", name="uq_uch_remit_no"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    remittance_no = Column(String(40), nullable=False)
    deposit_date = Column(Date, nullable=False)
    bank_name = Column(String(120), nullable=False)
    challan_no = Column(String(60), nullable=False)
    close_ids_json = Column(Text, nullable=False)
    expected_cash = Column(MONEY, nullable=False)
    expected_instruments = Column(MONEY, nullable=False)
    deposited_cash = Column(MONEY, nullable=False)
    deposited_instruments = Column(MONEY, nullable=False)
    deposit_variance = Column(MONEY, nullable=False, default=0)
    status = Column(String(15), nullable=False, default="SUBMITTED", index=True)  # SUBMITTED, CONFIRMED, MISMATCH
    prepared_by = Column(String(150), nullable=False)
    prepared_at = Column(DateTime, default=utcnow, nullable=False)
    credit_date = Column(Date, nullable=True)
    credited_amount = Column(MONEY, nullable=True)
    confirmed_by = Column(String(150), nullable=True)
    confirmed_at = Column(DateTime, nullable=True)
    remark = Column(Text, nullable=True)


class UchAdjustment(Base):
    """A write-off, a refund or a receipt to be cancelled: asked by one person, approved by another (UCH-FR-014)."""
    __tablename__ = "uch_adjustments"
    __table_args__ = (UniqueConstraint("tenant_id", "adjustment_no", name="uq_uch_adjustment_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    adjustment_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False)  # WRITE_OFF, REFUND, CANCEL
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False, index=True)
    user_id = Column(String(36), nullable=True)
    ward_id = Column(String(36), nullable=True, index=True)
    receipt_no = Column(String(40), nullable=True)
    amount = Column(MONEY, nullable=False)
    reason = Column(Text, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)  # ASKED, APPROVED, REFUSED
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decision_note = Column(Text, nullable=True)


# ------------------------------------------------------------------------------------------------
# Recovery, concessions, disputes, fines and pickups (UCH-FR-009 to 013, 020)
# ------------------------------------------------------------------------------------------------

class UchNotice(Base):
    """`step`: REMINDER, NOTICE, FINAL. The next step waits until `answer_by` has passed."""
    __tablename__ = "uch_notices"
    __table_args__ = (UniqueConstraint("tenant_id", "notice_no", name="uq_uch_notice_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    notice_no = Column(String(40), nullable=False)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    step = Column(String(10), nullable=False)
    amount = Column(MONEY, nullable=False)
    answer_by = Column(Date, nullable=False)
    sent_by = Column(String(150), nullable=False)
    sent_at = Column(DateTime, default=utcnow, nullable=False)


class UchCase(Base):
    """
    Money taken up for recovery: a persistent defaulter, damage beyond a deposit, or a parking contractor who has not paid (I-17). Worked here
    until Legal Cases is built; `outcome` comes back to the dues.
    """
    __tablename__ = "uch_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_uch_case_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    case_no = Column(String(40), nullable=False)
    kind = Column(String(12), nullable=False)  # DEFAULT, DAMAGE, CONTRACTOR, APPEAL
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    party = Column(String(200), nullable=False)
    amount = Column(MONEY, nullable=False)
    grounds = Column(Text, nullable=False)
    court_ref = Column(String(80), nullable=True)
    next_date = Column(Date, nullable=True)
    state = Column(String(8), nullable=False, default="OPEN", index=True)  # OPEN, CLOSED
    outcome = Column(String(12), nullable=True)  # RECOVERED, REDUCED, DROPPED
    allowed = Column(MONEY, nullable=True)       # what the order takes off
    outcome_note = Column(Text, nullable=True)
    opened_by = Column(String(150), nullable=False)
    opened_at = Column(DateTime, default=utcnow, nullable=False)
    closed_by = Column(String(150), nullable=True)
    closed_at = Column(DateTime, nullable=True)


class UchConcession(Base):
    """A share taken off the charge for a time: a poor household, a scheme (I-23) or a body the council exempts."""
    __tablename__ = "uch_concessions"
    __table_args__ = (UniqueConstraint("tenant_id", "concession_no", name="uq_uch_concession_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    concession_no = Column(String(40), nullable=False)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=False, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    code = Column(String(30), nullable=False)
    percent = Column(Numeric(5, 2), nullable=False)
    proof_no = Column(String(80), nullable=False)
    valid_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=False)
    state = Column(String(8), nullable=False, default="ASKED", index=True)  # ASKED, GIVEN, REFUSED, ENDED
    decide_by = Column(Date, nullable=False)
    asked_by = Column(String(150), nullable=False)
    asked_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    note = Column(Text, nullable=True)


class UchDispute(Base):
    """
    Somebody says a charge or fine is wrong (UCH-FR-013). It is raised at the grievance desk (I-08) and decided here within the time limit; what is
    disputed is left out of notices until then.
    """
    __tablename__ = "uch_disputes"
    __table_args__ = (UniqueConstraint("tenant_id", "dispute_no", name="uq_uch_dispute_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    dispute_no = Column(String(40), nullable=False)
    work_code = Column(String(20), nullable=False)
    ref_type = Column(String(12), nullable=False)
    ref_no = Column(String(40), nullable=False, index=True)
    user_id = Column(String(36), nullable=True, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    grounds = Column(Text, nullable=False)
    amount = Column(MONEY, nullable=False, default=0)
    channel = Column(String(10), nullable=False, default="DESK")  # DESK (grievance), COUNTER
    state = Column(String(10), nullable=False, default="OPEN", index=True)  # OPEN, WORKING, DECIDED, RETURNED
    due_at = Column(DateTime, nullable=False)
    level = Column(Integer, nullable=False, default=0)
    outcome = Column(String(10), nullable=True)  # CORRECT, REDUCED, REMOVED
    allowed = Column(MONEY, nullable=True)
    answer = Column(Text, nullable=True)
    filed_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)


class UchFine(Base):
    """
    A fine given on the spot with a photo and the place (UCH-FR-009). `state`: DUE, PAID, ADDED (to the property's dues), REMOVED. `times`: how many
    fines this person, property or vehicle has had within the city's look-back, this one included.
    """
    __tablename__ = "uch_fines"
    __table_args__ = (UniqueConstraint("tenant_id", "fine_no", name="uq_uch_fine_no"), Index("ix_uch_fine_who", "tenant_id", "mobile", "issued_on"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    fine_no = Column(String(40), nullable=False)
    offence_code = Column(String(20), nullable=False, index=True)
    offence = Column(String(160), nullable=False)
    amount = Column(MONEY, nullable=False)
    times = Column(Integer, nullable=False, default=1)
    name = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=True)
    vehicle_no = Column(String(15), nullable=True)
    user_id = Column(String(36), ForeignKey("uch_users.id"), nullable=True, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    place = Column(String(200), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    photo_ref = Column(String(60), nullable=False)
    note = Column(Text, nullable=True)
    state = Column(String(8), nullable=False, default="DUE", index=True)
    pay_by = Column(Date, nullable=False)
    issued_by = Column(String(150), nullable=False)
    issued_on = Column(Date, nullable=False)
    issued_at = Column(DateTime, default=utcnow, nullable=False)


class UchPickup(Base):
    """
    Waste to be fetched once for a charge: building debris, an event, garden waste, or a booking's clean-up. `state`: ASKED (to be paid), READY, DONE,
    CANCELLED. Kept here until Solid Waste plans the vehicles (I-06).
    """
    __tablename__ = "uch_pickups"
    __table_args__ = (UniqueConstraint("tenant_id", "pickup_no", name="uq_uch_pickup_no"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    pickup_no = Column(String(40), nullable=False)
    kind = Column(String(10), nullable=False, index=True)  # a code in the setting pickup.kinds
    for_type = Column(String(12), nullable=True)
    for_no = Column(String(40), nullable=True, index=True)
    name = Column(String(200), nullable=False)
    mobile = Column(String(15), nullable=True)
    username = Column(String(150), nullable=True, index=True)
    address = Column(Text, nullable=False)
    ward_id = Column(String(36), nullable=False, index=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    quantity = Column(QTY, nullable=False)
    charge = Column(MONEY, nullable=False, default=0)
    gst = Column(MONEY, nullable=False, default=0)
    pickup_on = Column(Date, nullable=False)
    state = Column(String(10), nullable=False, default="ASKED", index=True)
    vehicle = Column(String(40), nullable=True)
    actual_quantity = Column(QTY, nullable=True)
    photo_ref = Column(String(60), nullable=True)
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)
    note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
