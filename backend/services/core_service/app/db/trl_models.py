"""
Module 5 (TRL) - Trade Licences data model, phase 1 (the register and the fees).

Every table is prefixed `trl_` and carries `tenant_id` (the city). The fee rules are versioned: a council notification becomes
a fee schedule with the date it takes effect, and a licence year keeps a copy of the working it was charged on, so a later
change of rates never rewrites what a trader was asked to pay (TRL-T05). The establishment is the one record other
departments read (TRL-T18).
"""
import uuid

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.core.module_kit import utcnow
from app.db.session import Base


def _uuid() -> str:
    return str(uuid.uuid4())


MONEY = Numeric(14, 2)


class TrlCounter(Base):
    """Number series (licence numbers, receipts). Never reset, never reused."""
    __tablename__ = "trl_counters"

    tenant_id = Column(String(50), primary_key=True)
    name = Column(String(80), primary_key=True)
    value = Column(Integer, nullable=False, default=0)


class TrlAuditLog(Base):
    """Who changed what, append-only."""
    __tablename__ = "trl_audit_log"
    __table_args__ = (Index("ix_trl_audit_entity", "tenant_id", "entity_type", "entity_id"),)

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


class TrlTradeClass(Base):
    """
    A fee class: trades charged alike. `basis` says how its fee is worked out:
    AREA_ROAD (area x rate for the width of the road in front), AREA_SCALE (area x rate for the size of the unit, for industry)
    or PER_UNIT (beds or rooms x rate, for hostels and homestays; `unit` names the thing counted).
    """
    __tablename__ = "trl_trade_classes"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_trl_class_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(10), nullable=False)
    name = Column(String(120), nullable=False)
    basis = Column(String(12), nullable=False)
    unit = Column(String(20), nullable=True)
    examples = Column(String(200), nullable=True)
    display_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlTradeCategory(Base):
    """
    A kind of trade the city licenses (kirana, fuel station, hostel ...), in one fee class. `risk` sets how often it is inspected;
    a general trade gets its licence on self-certification and payment, the rest after an inspection within `decide_days`.
    """
    __tablename__ = "trl_trade_categories"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_trl_category_code"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    class_code = Column(String(10), nullable=False, index=True)
    risk = Column(String(10), nullable=False, default="LOW")  # LOW, MEDIUM, HIGH
    is_general = Column(Boolean, nullable=False, default=True)
    decide_days = Column(Integer, nullable=False, default=0)
    display_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlFeeSchedule(Base):
    """
    The fee rules notified by the council, in force from `effective_from` until the next schedule starts. Rules are JSON
    (see app/core/trl_calc.py FeeRules): road-width bands, industry scales, rates by class, the smallest fee, the temporary
    stall rate, the MSME concession and the late-fee steps. A schedule may be changed or withdrawn only before it starts.
    """
    __tablename__ = "trl_fee_schedules"
    __table_args__ = (UniqueConstraint("tenant_id", "effective_from", name="uq_trl_schedule_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    effective_from = Column(Date, nullable=False)
    reference = Column(String(200), nullable=False)  # the council resolution or government order
    source = Column(String(10), nullable=False, default="NOTIFIED")  # SAMPLE (demo rates) or NOTIFIED
    rules_json = Column(Text, nullable=False)
    note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlEstablishment(Base):
    """
    The establishment master (TRL-T18): one record per licensed trade, read by Property Tax, Water, User Charges and Fire NOC.
    `status`: IN_FORCE, NOT_RENEWED (the licence year ended unpaid), CLOSED, and later SUSPENDED and CANCELLED.
    """
    __tablename__ = "trl_establishments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "licence_no", name="uq_trl_licence_no"),
        Index("ix_trl_est_status", "tenant_id", "status"),
        Index("ix_trl_est_ward", "tenant_id", "ward_id"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    licence_no = Column(String(30), nullable=False)
    name = Column(String(200), nullable=False, index=True)
    owner_name = Column(String(150), nullable=False, index=True)
    owner_mobile = Column(String(15), nullable=True)
    category_id = Column(String(36), ForeignKey("trl_trade_categories.id"), nullable=False, index=True)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    door_no = Column(String(60), nullable=True)
    road_name = Column(String(150), nullable=False, index=True)
    road_width_ft = Column(Float, nullable=False)
    area_sqft = Column(Integer, nullable=False, default=0)
    units = Column(Integer, nullable=False, default=0)  # beds or rooms, for classes charged per unit
    ptx_property_id = Column(String(36), nullable=True, index=True)
    property_upin = Column(String(30), nullable=True, index=True)
    is_msme = Column(Boolean, nullable=False, default=False)
    status = Column(String(15), nullable=False, default="IN_FORCE")
    first_year = Column(Integer, nullable=False)  # licence year first licensed, 2018 for 2018-19
    valid_to = Column(Date, nullable=True)
    closed_on = Column(Date, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlLicenceYear(Base):
    """
    One licence year of one establishment (1 April to 31 March). `outcome`: NEW (first licence), ON_TIME, LATE (renewed with a
    late fee) or NOT_RENEWED. `working_json` is the fee as it was worked out, so the record always shows why.
    """
    __tablename__ = "trl_licence_years"
    __table_args__ = (UniqueConstraint("establishment_id", "year", name="uq_trl_licence_year"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=False, index=True)
    year = Column(Integer, nullable=False, index=True)
    outcome = Column(String(12), nullable=False)
    fee = Column(MONEY, nullable=False, default=0)
    late_percent = Column(Integer, nullable=False, default=0)
    late_fee = Column(MONEY, nullable=False, default=0)
    paid = Column(MONEY, nullable=False, default=0)
    paid_on = Column(Date, nullable=True)
    receipt_no = Column(String(40), nullable=True)
    pay_mode = Column(String(15), nullable=True)  # UPI, CARD, NETBANKING, CASH
    schedule_id = Column(String(36), nullable=True)
    working_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Phase 2: apply, decide, issue (TRL-T01 to T04, T16, T17, T19, T21)
# ------------------------------------------------------------------------------------------------

class TrlSetting(Base):
    """Versioned settings (service times, registration kinds, the certificate, account heads, links), each with the date it applies from."""
    __tablename__ = "trl_settings"
    __table_args__ = (Index("ix_trl_settings_key", "tenant_id", "key", "effective_from"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    key = Column(String(80), nullable=False)
    value_json = Column(Text, nullable=False)
    effective_from = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlCategoryNeed(Base):
    """
    A registration a trade needs before its licence is issued (TRL-T16, T17): a Fire NOC for a fuel station, food safety for a
    tiffin centre. `above_area` or `above_units` limit it to bigger places: a hostel needs a Fire NOC above 25 beds.
    """
    __tablename__ = "trl_category_needs"
    __table_args__ = (UniqueConstraint("category_id", "kind", name="uq_trl_category_need"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    category_id = Column(String(36), ForeignKey("trl_trade_categories.id"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    above_area = Column(Integer, nullable=True)
    above_units = Column(Integer, nullable=True)


class TrlApplication(Base):
    """
    An application for a licence (TRL-T01 to T04, T21). A general trade pays and gets its licence at once; the rest wait with
    the licensing desk for the service time (`due_on`), are approved, returned or rejected, and are issued when paid.
    `kind`: NEW, PART_AREA (part of a building), TEMPORARY (a stall for a few days, with no establishment).
    `status`: PAYMENT_DUE, WITH_DESK, RETURNED, REJECTED, ISSUED. The fee and its working are kept as they were quoted.
    """
    __tablename__ = "trl_applications"
    __table_args__ = (
        UniqueConstraint("tenant_id", "application_no", name="uq_trl_application_no"),
        Index("ix_trl_app_status", "tenant_id", "status"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_no = Column(String(30), nullable=False)
    kind = Column(String(12), nullable=False, default="NEW")
    status = Column(String(15), nullable=False)
    channel = Column(String(15), nullable=False, default="PORTAL")  # PORTAL, COUNTER, SINGLE_WINDOW
    category_id = Column(String(36), ForeignKey("trl_trade_categories.id"), nullable=True, index=True)
    trade_name = Column(String(200), nullable=False, index=True)  # the name on the signboard
    activity = Column(String(200), nullable=True)  # what a temporary stall sells
    applicant_name = Column(String(150), nullable=False, index=True)
    applicant_mobile = Column(String(15), nullable=True)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    door_no = Column(String(60), nullable=True)
    road_name = Column(String(150), nullable=True)
    road_width_ft = Column(Float, nullable=False, default=0)
    area_sqft = Column(Integer, nullable=False, default=0)
    units = Column(Integer, nullable=False, default=0)
    place_note = Column(String(200), nullable=True)  # an open plot or a ground, for a temporary stall
    ptx_property_id = Column(String(36), nullable=True, index=True)
    property_upin = Column(String(30), nullable=True, index=True)
    tenure = Column(String(10), nullable=True)  # OWN or RENT
    is_msme = Column(Boolean, nullable=False, default=False)
    udyam_no = Column(String(40), nullable=True)
    temp_from = Column(Date, nullable=True)
    temp_to = Column(Date, nullable=True)
    fee = Column(MONEY, nullable=False, default=0)
    working_json = Column(Text, nullable=True)
    schedule_id = Column(String(36), nullable=True)
    documents_json = Column(Text, nullable=False, default="[]")
    declarations_json = Column(Text, nullable=False, default="[]")
    conditions_json = Column(Text, nullable=False, default="[]")
    received_on = Column(Date, nullable=False, index=True)
    due_on = Column(Date, nullable=True, index=True)
    decided_on = Column(Date, nullable=True)
    decided_by = Column(String(150), nullable=True)
    paid_on = Column(Date, nullable=True)
    receipt_no = Column(String(40), nullable=True)
    licence_no = Column(String(30), nullable=True, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True, index=True)
    submitted_by = Column(String(150), nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlApplicationNote(Base):
    """The note sheet of an application: every note in order, from the trader, the inspector, the officer and the system."""
    __tablename__ = "trl_application_notes"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=False, index=True)
    kind = Column(String(12), nullable=False)  # APPLICANT, STAFF, DECISION, SYSTEM
    author = Column(String(150), nullable=False)
    author_label = Column(String(150), nullable=False)  # "K. Naresh, Licensing inspector"
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlRegistration(Base):
    """
    A registration from another authority that a trade holds (TRL-T16, T17): a Fire NOC, food safety, a drug licence. Given with
    the application and kept with the licence, so the record shows when each ends and a reminder goes 30 days before.
    """
    __tablename__ = "trl_registrations"
    __table_args__ = (Index("ix_trl_reg_valid", "tenant_id", "valid_to"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=True, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True, index=True)
    kind = Column(String(20), nullable=False)
    number = Column(String(60), nullable=False)
    valid_to = Column(Date, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlBusinessProfile(Base):
    """
    What kind of business holds the licence and its PAN: given with the application (TRL-T01) and carried to the trade when
    the licence is issued. The kind decides which papers are asked for (a firm's deed, a company's certificate) and which PAN
    letters can be right.
    """
    __tablename__ = "trl_business_profiles"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=True, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True, index=True)
    constitution = Column(String(20), nullable=False)
    pan = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlCitizenLink(Base):
    """A licence listed under a trader's sign-in: issued from their application, or claimed with the licence number and mobile."""
    __tablename__ = "trl_citizen_links"
    __table_args__ = (UniqueConstraint("tenant_id", "username", "establishment_id", name="uq_trl_citizen_link"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    username = Column(String(150), nullable=False, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=False)
    how = Column(String(10), nullable=False, default="APPLIED")  # APPLIED, CLAIMED
    linked_at = Column(DateTime, default=utcnow, nullable=False)


class TrlLedger(Base):
    """
    The money ledger (TRL-T19), in the same shape as Property Tax and Water so Finance posts it with the same engine (I-09).
    `amount` is signed: a fee raises what is owed, a payment lowers it. Rows are never changed or deleted.
    `bucket`: CURRENT (the year's fee), PENALTY (late fees), ADVANCE (paid in excess).
    """
    __tablename__ = "trl_ledger"
    __table_args__ = (Index("ix_trl_ledger_date", "tenant_id", "entry_date"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True, index=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=True, index=True)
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


class TrlReceipt(Base):
    """A receipt for every payment. Never edited; a mistake is undone by a reversal."""
    __tablename__ = "trl_receipts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "receipt_no", name="uq_trl_receipt_no"),
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_trl_receipt_idem"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    receipt_no = Column(String(40), nullable=False)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True, index=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=True, index=True)
    ward_id = Column(String(36), nullable=True, index=True)
    amount = Column(MONEY, nullable=False)
    payment_mode = Column(String(20), nullable=False)  # UPI, CARD, NETBANKING, CASH, CHEQUE
    channel = Column(String(20), nullable=False)       # PORTAL, COUNTER
    gateway_txn_id = Column(String(80), nullable=True, index=True)
    idempotency_key = Column(String(80), nullable=False)
    payer_name = Column(String(150), nullable=True)
    payer_mobile = Column(String(15), nullable=True)
    allocation_json = Column(Text, nullable=False, default="{}")
    status = Column(String(15), nullable=False, default="VALID", index=True)  # VALID, CANCELLED, BOUNCED
    status_reason = Column(Text, nullable=True)
    verification_code = Column(String(20), nullable=False)
    day_close_id = Column(String(36), nullable=True, index=True)
    collected_by = Column(String(150), nullable=False, index=True)
    receipt_date = Column(Date, nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlDayClose(Base):
    """Day-end closing of cash taken at the licensing counter, checked by the cashier. Used once the counter takes cash."""
    __tablename__ = "trl_day_closes"
    __table_args__ = (UniqueConstraint("tenant_id", "collector", "close_date", name="uq_trl_day_close"),)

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


class TrlRemittance(Base):
    """Cash and cheques from checked day-end closings, banked and confirmed against the bank credit (FIN-F10)."""
    __tablename__ = "trl_remittances"
    __table_args__ = (UniqueConstraint("tenant_id", "challan_no", name="uq_trl_remit_challan"),
                      UniqueConstraint("tenant_id", "remittance_no", name="uq_trl_remit_no"))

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


# ------------------------------------------------------------------------------------------------
# Phase 3: renewals and changes (TRL-T06 to T11, T15)
# ------------------------------------------------------------------------------------------------

class TrlNotice(Base):
    """
    A notice sent to a trade: a renewal reminder to a licence that has ended (TRL-T07), or a show-cause notice before a licence
    is suspended or cancelled (TRL-T10). `channel`: SMS when a mobile is on record, otherwise POST.
    """
    __tablename__ = "trl_notices"
    __table_args__ = (UniqueConstraint("tenant_id", "notice_no", name="uq_trl_notice_no"), Index("ix_trl_notice_est", "establishment_id", "kind"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=False)
    kind = Column(String(12), nullable=False)  # RENEWAL, SHOW_CAUSE
    notice_no = Column(String(30), nullable=False)
    issued_on = Column(Date, nullable=False, index=True)
    channel = Column(String(10), nullable=False)
    amount = Column(MONEY, nullable=True)
    reply_by = Column(Date, nullable=True)
    text = Column(Text, nullable=False)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlCase(Base):
    """
    A case heard by the Commissioner: a show-cause before suspending or cancelling a licence (TRL-T10), or a trader's revision
    petition against a late fee (TRL-T15). Registered with Legal (I-17, I-30); until that module is linked the number comes
    from this register. `status`: OPEN, RECOMMENDED (the licensing officer has advised), DECIDED.
    """
    __tablename__ = "trl_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_no", name="uq_trl_case_no"), Index("ix_trl_case_status", "tenant_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    case_no = Column(String(30), nullable=False)
    kind = Column(String(12), nullable=False)  # SHOW_CAUSE, REVISION
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=False, index=True)
    notice_id = Column(String(36), ForeignKey("trl_notices.id"), nullable=True)
    status = Column(String(12), nullable=False, default="OPEN")
    reason = Column(Text, nullable=False)  # why: the ground for a show-cause, or what the petition says
    proposal = Column(String(12), nullable=True)  # SUSPEND or CANCEL, for a show-cause
    found = Column(Text, nullable=True)  # what was found, word for word in the notice
    year = Column(Integer, nullable=True)  # the licence year a petition is about
    amount = Column(MONEY, nullable=True)  # the late fee in question
    filed_on = Column(Date, nullable=False)
    reply_by = Column(Date, nullable=True)
    hearing_on = Column(Date, nullable=True)
    recommendation = Column(String(12), nullable=True)  # KEEP, REDUCE, WAIVE (petition); the officer's advice
    recommended_percent = Column(Integer, nullable=True)
    recommended_by = Column(String(150), nullable=True)
    decision = Column(String(12), nullable=True)  # DROP, SUSPEND, CANCEL (show-cause); KEEP, REDUCE, WAIVE (petition)
    decided_percent = Column(Integer, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_on = Column(Date, nullable=True)
    refund = Column(MONEY, nullable=True)
    suspend_until = Column(Date, nullable=True)
    notes_json = Column(Text, nullable=False, default="[]")
    filed_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlChangeRequest(Base):
    """
    What an application to change a licence asks (TRL-T08, T09, T11): the licence as it was and as it is to be, the fee already
    paid this year, and the day a trade closes. The licence keeps its number.
    """
    __tablename__ = "trl_change_requests"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=False, unique=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=False, index=True)
    before_json = Column(Text, nullable=False)
    after_json = Column(Text, nullable=False)
    paid_this_year = Column(MONEY, nullable=False, default=0)
    close_from = Column(Date, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Phase 4: inspections, places that may be trading without a licence, and the monthly drive
# ------------------------------------------------------------------------------------------------

class TrlInspection(Base):
    """
    A visit by a licensing inspector (TRL-T14, T12). A routine visit to a high- or medium-risk trade falls due every few months
    (a setting); a drive visit checks a low-risk licence picked at random, or a place that may be trading without a licence.
    `kind`: ROUTINE, DRIVE_SAMPLE, DRIVE_PLACE. `status`: DUE, DONE, CANCELLED. `result`: CLEAR or FINDINGS for a licensed
    trade; TRADING, NOT_A_TRADE or NOT_FOUND for a place.
    """
    __tablename__ = "trl_inspections"
    __table_args__ = (
        Index("ix_trl_insp_due", "tenant_id", "status", "due_on"),
        Index("ix_trl_insp_inspector", "tenant_id", "inspector", "status"),
        Index("ix_trl_insp_est", "establishment_id", "status"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    kind = Column(String(15), nullable=False)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True)
    suspect_id = Column(String(36), ForeignKey("trl_suspects.id"), nullable=True, index=True)
    drive_id = Column(String(36), ForeignKey("trl_drives.id"), nullable=True, index=True)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    risk = Column(String(10), nullable=False)  # HIGH, MEDIUM, LOW: the trade's risk on the day the visit was set
    due_on = Column(Date, nullable=False)
    inspector = Column(String(150), nullable=False)
    status = Column(String(10), nullable=False, default="DUE")
    result = Column(String(15), nullable=True)
    findings = Column(Integer, nullable=False, default=0)
    answers_json = Column(Text, nullable=False, default="[]")  # [{question, ok}]
    note = Column(Text, nullable=True)
    photos_json = Column(Text, nullable=False, default="[]")  # [{name, ref}]
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    distance_m = Column(Integer, nullable=True)  # from the property on record, when both are known
    done_on = Column(Date, nullable=True)
    done_at = Column(DateTime, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlSignal(Base):
    """
    One record elsewhere that says a trade may run at a place (TRL-T13): property tax use, a commercial power connection, a
    signboard in the survey photos, a complaint, or rooms offered online. Property tax use is read from Property Tax each
    match; the outside records arrive as feeds under data-sharing agreements. `sample` marks rows loaded for the demonstration.
    """
    __tablename__ = "trl_signals"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "ref", name="uq_trl_signal_ref"), Index("ix_trl_signal_place", "tenant_id", "place_key"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    source = Column(String(15), nullable=False)  # PROPERTY_TAX, POWER, PHOTO, COMPLAINT, ONLINE
    ref = Column(String(80), nullable=False)
    place_key = Column(String(120), nullable=False)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    door_no = Column(String(60), nullable=True)
    road_name = Column(String(150), nullable=True)
    property_upin = Column(String(30), nullable=True)
    category_id = Column(String(36), ForeignKey("trl_trade_categories.id"), nullable=True)  # the trade the record suggests
    sign_text = Column(String(150), nullable=True)
    text = Column(Text, nullable=False)
    seen_on = Column(Date, nullable=False)
    sample = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlSuspect(Base):
    """
    A place that may be trading without a licence: the signals at one place, put together by the nightly match (TRL-T13).
    `status`: NEW, IN_DRIVE (sent to the field), NOTICE (found trading and told to apply), LICENSED, CLOSED.
    """
    __tablename__ = "trl_suspects"
    __table_args__ = (
        UniqueConstraint("tenant_id", "ref_no", name="uq_trl_suspect_ref"),
        UniqueConstraint("tenant_id", "place_key", name="uq_trl_suspect_place"),
        Index("ix_trl_suspect_status", "tenant_id", "status"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_no = Column(String(30), nullable=False)
    place_key = Column(String(120), nullable=False)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    door_no = Column(String(60), nullable=True)
    road_name = Column(String(150), nullable=True)
    property_upin = Column(String(30), nullable=True, index=True)
    category_id = Column(String(36), ForeignKey("trl_trade_categories.id"), nullable=True)
    sign_text = Column(String(150), nullable=True)
    sources = Column(String(120), nullable=False, default="")  # the sources that agree, comma separated
    score = Column(Integer, nullable=False, default=0)
    found_on = Column(Date, nullable=False)
    status = Column(String(10), nullable=False, default="NEW")
    drive_id = Column(String(36), ForeignKey("trl_drives.id"), nullable=True)
    notice_on = Column(Date, nullable=True)
    reply_by = Column(Date, nullable=True)
    application_id = Column(String(36), ForeignKey("trl_applications.id"), nullable=True)
    penalty_percent = Column(Integer, nullable=True)
    penalty = Column(MONEY, nullable=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=True)
    outcome = Column(Text, nullable=True)
    closed_on = Column(Date, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlDrive(Base):
    """
    The monthly verification drive (TRL-T12): places picked from the unlicensed list and a random sample of low-risk licences,
    sent to the inspectors' phones together, due by the month's end. `status`: PLANNING, SENT.
    """
    __tablename__ = "trl_drives"
    __table_args__ = (UniqueConstraint("tenant_id", "month", name="uq_trl_drive_month"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    drive_no = Column(String(30), nullable=False)
    month = Column(String(7), nullable=False)  # 2026-12
    status = Column(String(10), nullable=False, default="PLANNING")
    due_on = Column(Date, nullable=False)
    sample_size = Column(Integer, nullable=False, default=0)
    sent_on = Column(Date, nullable=True)
    sent_by = Column(String(150), nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Phase 5: street vending (TRL-T22 to T26), under the Street Vendors (Protection of Livelihood and Regulation of Street
# Vending) Act, 2014: the survey, the Town Vending Committee, zones, the lottery, certificates of vending, food trucks and
# night markets, and enforcement
# ------------------------------------------------------------------------------------------------

class TrlVendZone(Base):
    """A vending zone the Town Vending Committee set (TRL-T23). `kind`: FREE, RESTRICTED (spots go by lottery when vendors
    outnumber them) or NONE (no vending)."""
    __tablename__ = "trl_vend_zones"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_trl_vend_zone"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    kind = Column(String(12), nullable=False)
    spots = Column(Integer, nullable=False, default=0)
    hours = Column(String(150), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlVendor(Base):
    """
    A street vendor counted in the survey (TRL-T22, T24). `status`: CERTIFIED (holds a certificate of vending and an ID card),
    WAITING (in order for a spot), NOT_ELIGIBLE, CANCELLED. `kind`: STATIONARY, MOBILE, TIME_SHARED. `social`: GENERAL, SC,
    ST, OBC, MINORITY, as declared at the survey.
    """
    __tablename__ = "trl_vendors"
    __table_args__ = (UniqueConstraint("tenant_id", "survey_no", name="uq_trl_vendor_survey"), Index("ix_trl_vendor_zone", "tenant_id", "zone_id", "status"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    survey_no = Column(String(30), nullable=False)
    survey_year = Column(Integer, nullable=False)
    name = Column(String(150), nullable=False, index=True)
    mobile = Column(String(15), nullable=True)
    is_woman = Column(Boolean, nullable=False, default=False)
    social = Column(String(10), nullable=False, default="GENERAL")
    has_disability = Column(Boolean, nullable=False, default=False)
    goods = Column(String(120), nullable=False)
    kind = Column(String(12), nullable=False, default="STATIONARY")
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=True)
    status = Column(String(12), nullable=False, default="WAITING")
    cov_no = Column(String(30), nullable=True, index=True)  # certificate of vending
    spot_no = Column(String(10), nullable=True)
    issued_on = Column(Date, nullable=True)
    valid_to = Column(Date, nullable=True)
    waiting_rank = Column(Integer, nullable=True)
    not_eligible_reason = Column(String(200), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlTvcDecision(Base):
    """What the Town Vending Committee decided (TRL-T22): a zone set or changed, a lottery, a move, hours. Every change to a
    zone is made by a decision."""
    __tablename__ = "trl_tvc_decisions"
    __table_args__ = (UniqueConstraint("tenant_id", "ref_no", name="uq_trl_tvc_ref"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_no = Column(String(30), nullable=False)
    decided_on = Column(Date, nullable=False, index=True)
    kind = Column(String(12), nullable=False)  # ZONE, LOTTERY, RELOCATION, HOURS, OTHER
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=True)
    text = Column(Text, nullable=False)
    recorded_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlTvcMember(Base):
    """A member of the Town Vending Committee. `role`: CHAIR, OFFICIAL, VENDOR (elected by vendors), CIVIL (resident welfare,
    market and trade associations, NGOs)."""
    __tablename__ = "trl_tvc_members"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    role = Column(String(10), nullable=False)
    is_woman = Column(Boolean, nullable=False, default=False)
    term_to = Column(Date, nullable=True)


class TrlVendLottery(Base):
    """A draw for the free spots of a restricted zone (TRL-T24): the seed is kept, so anyone can run it again and get the same."""
    __tablename__ = "trl_vend_lotteries"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=False)
    drawn_on = Column(Date, nullable=False)
    spots = Column(Integer, nullable=False)
    entrants = Column(Integer, nullable=False)
    seed = Column(Integer, nullable=False)
    result_json = Column(Text, nullable=False)  # [{vendorId, surveyNo, spot, kept}]
    decision_id = Column(String(36), ForeignKey("trl_tvc_decisions.id"), nullable=True)
    drawn_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


class TrlMobileUnit(Base):
    """A food truck, a gas cart or a night market (TRL-T25), licensed for a place or a route and its hours, with its gas and
    fire check every few weeks. `kind`: FOOD_TRUCK, ROUTE_TRUCK, GAS_CART, NIGHT_MARKET."""
    __tablename__ = "trl_mobile_units"
    __table_args__ = (UniqueConstraint("tenant_id", "licence_no", name="uq_trl_mobile_unit"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    licence_no = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    kind = Column(String(15), nullable=False)
    operator = Column(String(150), nullable=False)
    place = Column(String(200), nullable=False)
    hours = Column(String(120), nullable=False)
    stalls = Column(Integer, nullable=False, default=1)
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=True)
    valid_to = Column(Date, nullable=False)
    gas_checked_on = Column(Date, nullable=True)
    gas_ok = Column(Boolean, nullable=True)
    gas_note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlVendAction(Base):
    """
    Enforcement (TRL-T26): a written warning, a fine, or goods seized, with the list given to the vendor. A fine is paid at the
    licensing counter and posted to Finance; seized goods go back the same day when they spoil, otherwise within the working
    days the Act and the scheme set. `status`: fine DUE, PAID or WAIVED; seizure HELD or RETURNED; warning DONE.
    """
    __tablename__ = "trl_vend_actions"
    __table_args__ = (UniqueConstraint("tenant_id", "ref_no", name="uq_trl_vend_action"), Index("ix_trl_vend_action_day", "tenant_id", "on_date"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_no = Column(String(30), nullable=False)
    vendor_id = Column(String(36), ForeignKey("trl_vendors.id"), nullable=True)
    vendor_name = Column(String(150), nullable=False)
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=True)
    place = Column(String(200), nullable=False)
    on_date = Column(Date, nullable=False)
    kind = Column(String(10), nullable=False)  # WARNING, FINE, SEIZURE
    reason = Column(String(200), nullable=False)
    amount = Column(MONEY, nullable=True)
    items_json = Column(Text, nullable=False, default="[]")
    perishable = Column(Boolean, nullable=False, default=False)
    return_by = Column(Date, nullable=True)
    status = Column(String(10), nullable=False)
    closed_on = Column(Date, nullable=True)
    receipt_no = Column(String(40), nullable=True)
    note = Column(Text, nullable=True)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlRelocation(Base):
    """Vendors moved from one zone to another on the committee's decision, with the notice the Act requires (TRL-T26)."""
    __tablename__ = "trl_relocations"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    from_zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=False)
    to_zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=False)
    decision_id = Column(String(36), ForeignKey("trl_tvc_decisions.id"), nullable=True)
    notice_on = Column(Date, nullable=False)
    move_by = Column(Date, nullable=False)
    vendors_json = Column(Text, nullable=False, default="[]")  # [{vendorId, movedOn}]
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class TrlVendDispute(Base):
    """A vendor's appeal against a fine, a seizure, a move or a lottery, heard by the grievance and dispute committee, or taken
    to court. `status`: WITH_COMMITTEE, IN_COURT, DECIDED."""
    __tablename__ = "trl_vend_disputes"

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    vendor_id = Column(String(36), ForeignKey("trl_vendors.id"), nullable=True)
    vendor_name = Column(String(150), nullable=False)
    about = Column(String(200), nullable=False)
    filed_on = Column(Date, nullable=False)
    status = Column(String(15), nullable=False)
    case_ref = Column(String(80), nullable=True)  # a court case reference, e.g. "Writ petition 18421 of 2026"
    outcome = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# ------------------------------------------------------------------------------------------------
# Trades on the map (GIS phase G1): where a trade, an application or a place that may be trading stands
# ------------------------------------------------------------------------------------------------

class TrlPlace(Base):
    """
    Where one record stands on the map, when it is known better than its property plot: an inspector's phone at the visit
    (INSPECTOR_GPS), a pin an officer or the trader dropped (OFFICER_PIN, APPLICANT_PIN), or, in the demonstration city only,
    a sample position along the trade's road (SAMPLE). Records with no row here stand on their Property Tax plot, else at their
    ward's centre (see app/api/v1/trl/places.py). Every move is kept in the audit log.
    `ref_kind`: ESTABLISHMENT, APPLICATION or SUSPECT.
    """
    __tablename__ = "trl_places"
    __table_args__ = (
        UniqueConstraint("tenant_id", "ref_kind", "ref_id", name="uq_trl_place_ref"),
        Index("ix_trl_place_kind", "tenant_id", "ref_kind"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_kind = Column(String(15), nullable=False)
    ref_id = Column(String(36), nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    source = Column(String(15), nullable=False)
    accuracy_m = Column(Integer, nullable=True)
    set_by = Column(String(150), nullable=False)
    set_at = Column(DateTime, default=utcnow, nullable=False)


class TrlDriveLapsed(Base):
    """
    A licence not renewed that an officer put into a month's drive from the City Map (GIS phase G2). Sending the drive gives
    the inspector of its ward a visit to it (kind DRIVE_LAPSED).
    """
    __tablename__ = "trl_drive_lapsed"
    __table_args__ = (UniqueConstraint("drive_id", "establishment_id", name="uq_trl_drive_lapsed"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    drive_id = Column(String(36), ForeignKey("trl_drives.id"), nullable=False, index=True)
    establishment_id = Column(String(36), ForeignKey("trl_establishments.id"), nullable=False)
    added_by = Column(String(150), nullable=False)
    added_at = Column(DateTime, default=utcnow, nullable=False)


class TrlVisitProof(Base):
    """
    Where the inspector's phone was when a visit was reported (GIS phase G5), and where the shop stood then. `status`:
    ON_SITE, AWAY (with `away_reason`), FIRST_FIX (the shop's position was only approximate) or NO_POSITION. `placed` says the
    shop's position was set from this visit. The shop's position is copied here, so a later move does not rewrite history.
    """
    __tablename__ = "trl_visit_proofs"
    __table_args__ = (
        UniqueConstraint("inspection_id", name="uq_trl_visit_proof"),
        Index("ix_trl_visit_proof_day", "tenant_id", "recorded_on"),
    )

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    inspection_id = Column(String(36), ForeignKey("trl_inspections.id"), nullable=False)
    status = Column(String(12), nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    accuracy_m = Column(Integer, nullable=True)
    shop_latitude = Column(Float, nullable=True)
    shop_longitude = Column(Float, nullable=True)
    shop_source = Column(String(15), nullable=True)
    distance_m = Column(Integer, nullable=True)
    away_reason = Column(Text, nullable=True)
    placed = Column(Boolean, nullable=False, default=False)
    recorded_by = Column(String(150), nullable=False)
    recorded_on = Column(Date, nullable=False)
    recorded_at = Column(DateTime, default=utcnow, nullable=False)


class TrlZoneShape(Base):
    """
    Where a vending zone lies (GIS phase G4): its outline as GeoJSON, with the box around it. `source`: DRAWN on the City Map,
    IMPORTED from the city's survey, or SAMPLE in the demonstration city, which is approximate and decides nothing.
    """
    __tablename__ = "trl_zone_shapes"
    __table_args__ = (UniqueConstraint("tenant_id", "zone_id", name="uq_trl_zone_shape"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=False)
    geometry_json = Column(Text, nullable=False)
    min_lng = Column(Float, nullable=False)
    min_lat = Column(Float, nullable=False)
    max_lng = Column(Float, nullable=False)
    max_lat = Column(Float, nullable=False)
    source = Column(String(10), nullable=False)
    approximate = Column(Boolean, nullable=False, default=False)
    set_by = Column(String(150), nullable=False)
    set_at = Column(DateTime, default=utcnow, nullable=False)


class TrlSpotPlace(Base):
    """Where one numbered spot of a vending zone is (GIS phase G4). Who holds it comes from the vendors, by zone and number."""
    __tablename__ = "trl_spot_places"
    __table_args__ = (UniqueConstraint("zone_id", "spot_no", name="uq_trl_spot_place"), Index("ix_trl_spot_zone", "tenant_id", "zone_id"))

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    zone_id = Column(String(36), ForeignKey("trl_vend_zones.id"), nullable=False)
    spot_no = Column(Integer, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    source = Column(String(10), nullable=False)
    set_by = Column(String(150), nullable=False)
    set_at = Column(DateTime, default=utcnow, nullable=False)


class TrlRoadCheck(Base):
    """
    The road in front of a trade, three ways (GIS phase G3): what the applicant typed, what the city's road layer says, and
    what an officer measured at the place. The measured width is the one the fee follows; a difference goes to Town Planning.
    `ref_kind`: APPLICATION or ESTABLISHMENT.
    """
    __tablename__ = "trl_road_checks"
    __table_args__ = (UniqueConstraint("tenant_id", "ref_kind", "ref_id", name="uq_trl_road_check"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    tenant_id = Column(String(50), nullable=False, index=True)
    ref_kind = Column(String(15), nullable=False)
    ref_id = Column(String(36), nullable=False)
    ref_no = Column(String(30), nullable=False)
    ward_id = Column(String(36), ForeignKey("wards.id"), nullable=False)
    road_name = Column(String(150), nullable=True)
    typed_ft = Column(Float, nullable=True)
    map_ft = Column(Float, nullable=True)
    map_approximate = Column(Boolean, nullable=False, default=False)
    measured_ft = Column(Float, nullable=True)
    measured_by = Column(String(150), nullable=True)
    measured_on = Column(Date, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
