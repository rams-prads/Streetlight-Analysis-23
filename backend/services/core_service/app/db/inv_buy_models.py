"""
Buying for the stores (SRS INV-FR-003, 005, 006, 007): the year's buying plan, rate contracts, purchases with their quotations and committee minutes, orders
with delivery dates, and goods received with their inspection.

Suppliers are Finance's payees; an order's budget is set aside in Finance. Neither is copied here: only the id, and the number people quote.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.db.session import Base

from .inv_models import MONEY, QTY, _at, _by, _pk, _tenant

PERCENT = Numeric(5, 2)


class InvPlan(Base):
    """What the city means to buy in a year (INV-FR-003)."""
    __tablename__ = "inv_plans"
    __table_args__ = (UniqueConstraint("tenant_id", "year", name="uq_inv_plan_year"),)

    id = _pk()
    tenant_id = _tenant()
    year = Column(String(9), nullable=False)  # 2026-27
    growth_percent = Column(PERCENT, nullable=False, default=0)
    state = Column(String(8), nullable=False, default="DRAFT")  # DRAFT, SENT, APPROVED
    made_by = _by()
    made_at = _at()
    sent_at = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decide_note = Column(String(500), nullable=True)


class InvPlanLine(Base):
    __tablename__ = "inv_plan_lines"
    __table_args__ = (UniqueConstraint("plan_id", "department", "item_id", name="uq_inv_plan_line"),)

    id = _pk()
    tenant_id = _tenant()
    plan_id = Column(String(36), ForeignKey("inv_plans.id"), nullable=False, index=True)
    department = Column(String(20), nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    used = Column(QTY, nullable=False, default=0)  # what a year takes at the present rate
    quantity = Column(QTY, nullable=False)
    rate = Column(MONEY, nullable=False)  # with tax
    head_code = Column(String(20), nullable=True)  # the Finance account and function it is budgeted under
    function_code = Column(String(20), nullable=True)
    note = Column(String(300), nullable=True)


class InvRateContract(Base):
    """A price agreed with a supplier for a time: an order can be placed at once (INV-FR-005)."""
    __tablename__ = "inv_rate_contracts"
    __table_args__ = (Index("ix_inv_contract_item", "tenant_id", "item_id"),)

    id = _pk()
    tenant_id = _tenant()
    contract_no = Column(String(60), nullable=False)
    vendor_id = Column(String(36), nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    rate = Column(MONEY, nullable=False)  # before tax
    gst_percent = Column(PERCENT, nullable=False, default=0)
    delivery_days = Column(Integer, nullable=False, default=15)
    valid_from = Column(Date, nullable=False)
    valid_to = Column(Date, nullable=False)
    ended_on = Column(Date, nullable=True)
    end_reason = Column(String(300), nullable=True)
    created_by = _by()
    created_at = _at()


class InvPurchase(Base):
    """One purchase, from the need to the order (INV-FR-005)."""
    __tablename__ = "inv_purchases"
    __table_args__ = (UniqueConstraint("tenant_id", "purchase_no", name="uq_inv_purchase_no"), Index("ix_inv_purchase_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    purchase_no = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    reason = Column(String(500), nullable=False)
    store_id = Column(String(36), nullable=False)  # where the goods are to come
    needed_by = Column(Date, nullable=False)
    on_gem = Column(Boolean, nullable=False, default=False)
    est_value = Column(MONEY, nullable=False, default=0)
    proposed_route = Column(String(12), nullable=True)
    route = Column(String(12), nullable=False)
    route_reason = Column(String(500), nullable=True)  # why not the one the rules propose
    reference = Column(String(80), nullable=True)  # the tender or GeM bid
    split_json = Column(Text, nullable=True)  # recent purchases of the same items that together need a stricter route
    split_reason = Column(String(500), nullable=True)
    few_quotes_reason = Column(String(500), nullable=True)
    quote_id = Column(String(36), nullable=True)  # the offer chosen
    choice_reason = Column(String(500), nullable=True)  # why not the lowest
    value = Column(MONEY, nullable=True)  # at the price chosen
    minutes_on = Column(Date, nullable=True)
    minutes_text = Column(Text, nullable=True)
    members_json = Column(Text, nullable=True)  # the committee: name and post
    needs = Column(String(12), nullable=False, default="OFFICER")  # who decides: OFFICER, COMMISSIONER
    state = Column(String(9), nullable=False, default="DRAFT")  # DRAFT, ASKED, APPROVED, ORDERED, REFUSED, CANCELLED
    asked_by = _by()
    asked_at = _at()
    sent_at = Column(DateTime, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decide_note = Column(String(500), nullable=True)
    over_budget_reason = Column(String(500), nullable=True)  # the Commissioner let it go beyond the budget


class InvPurchaseLine(Base):
    __tablename__ = "inv_purchase_lines"

    id = _pk()
    tenant_id = _tenant()
    purchase_id = Column(String(36), ForeignKey("inv_purchases.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False, index=True)
    quantity = Column(QTY, nullable=False)
    est_rate = Column(MONEY, nullable=False, default=0)  # with tax
    spec = Column(String(500), nullable=True)


class InvQuote(Base):
    """What one supplier offers for a purchase."""
    __tablename__ = "inv_quotes"

    id = _pk()
    tenant_id = _tenant()
    purchase_id = Column(String(36), ForeignKey("inv_purchases.id"), nullable=False, index=True)
    vendor_id = Column(String(36), nullable=True)  # None: not among Finance's payees yet
    vendor_name = Column(String(150), nullable=False)
    maker = Column(String(150), nullable=True)
    reference = Column(String(80), nullable=True)
    quoted_on = Column(Date, nullable=False)
    valid_until = Column(Date, nullable=True)
    delivery_days = Column(Integer, nullable=False)
    accepted = Column(Boolean, nullable=False, default=True)  # meets what was asked for
    refusal = Column(String(300), nullable=True)
    total = Column(MONEY, nullable=False)
    file_ref = Column(String(60), nullable=True)
    added_by = _by()
    added_at = _at()


class InvQuoteLine(Base):
    __tablename__ = "inv_quote_lines"

    id = _pk()
    tenant_id = _tenant()
    quote_id = Column(String(36), ForeignKey("inv_quotes.id"), nullable=False, index=True)
    purchase_line_id = Column(String(36), ForeignKey("inv_purchase_lines.id"), nullable=False)
    rate = Column(MONEY, nullable=False)  # before tax
    gst_percent = Column(PERCENT, nullable=False, default=0)


class InvOrder(Base):
    """A purchase order (INV-FR-006)."""
    __tablename__ = "inv_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "order_no", name="uq_inv_order_no"), Index("ix_inv_order_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    order_no = Column(String(40), nullable=False)
    purchase_no = Column(String(40), nullable=False, index=True)
    vendor_id = Column(String(36), nullable=False, index=True)
    vendor_name = Column(String(150), nullable=False)
    store_id = Column(String(36), nullable=False)
    route = Column(String(12), nullable=False)
    gem_no = Column(String(60), nullable=True)
    ordered_on = Column(Date, nullable=False)
    amount = Column(MONEY, nullable=False)
    terms = Column(Text, nullable=True)
    percent_a_week = Column(PERCENT, nullable=False, default=0)  # penalty for late delivery, as the order says
    most_percent = Column(PERCENT, nullable=False, default=0)
    commitment_id = Column(String(36), nullable=True, index=True)  # the budget set aside in Finance
    commitment_no = Column(String(20), nullable=True)
    head_id = Column(String(36), nullable=True)
    state = Column(String(9), nullable=False, default="OPEN")  # OPEN, PART, DONE, CLOSED, CANCELLED
    close_reason = Column(String(500), nullable=True)
    closed_at = Column(DateTime, nullable=True)
    released = Column(Boolean, nullable=False, default=False)  # Finance has let go of what was not used
    created_by = _by()
    created_at = _at()


class InvOrderLine(Base):
    __tablename__ = "inv_order_lines"

    id = _pk()
    tenant_id = _tenant()
    order_id = Column(String(36), ForeignKey("inv_orders.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False, index=True)
    spec = Column(String(500), nullable=True)
    quantity = Column(QTY, nullable=False)
    rate = Column(MONEY, nullable=False)  # before tax
    gst_percent = Column(PERCENT, nullable=False, default=0)
    amount = Column(MONEY, nullable=False)  # with tax
    received = Column(QTY, nullable=False, default=0)  # accepted at inspection


class InvOrderDue(Base):
    """How much of a line is to come by which day."""
    __tablename__ = "inv_order_dues"

    id = _pk()
    tenant_id = _tenant()
    order_id = Column(String(36), ForeignKey("inv_orders.id"), nullable=False, index=True)
    line_id = Column(String(36), ForeignKey("inv_order_lines.id"), nullable=False)
    due_on = Column(Date, nullable=False, index=True)
    first_due_on = Column(Date, nullable=False)  # before any extension
    quantity = Column(QTY, nullable=False)


class InvReceipt(Base):
    """Goods received note: what came, counted by one person and inspected by another (INV-FR-007)."""
    __tablename__ = "inv_receipts"
    __table_args__ = (UniqueConstraint("tenant_id", "receipt_no", name="uq_inv_receipt_no"), Index("ix_inv_receipt_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    receipt_no = Column(String(40), nullable=False)
    order_id = Column(String(36), ForeignKey("inv_orders.id"), nullable=False, index=True)
    store_id = Column(String(36), nullable=False)
    challan_no = Column(String(60), nullable=False)
    challan_on = Column(Date, nullable=False)
    came_on = Column(Date, nullable=False)
    vehicle_no = Column(String(20), nullable=True)
    state = Column(String(9), nullable=False, default="COUNTED")  # COUNTED, INSPECTED, CANCELLED
    inspect_by = Column(Date, nullable=False)
    received_by = _by()
    received_at = _at()
    inspected_by = Column(String(150), nullable=True)
    inspected_at = Column(DateTime, nullable=True)
    how = Column(String(6), nullable=True)  # LOOKED, TESTED by a laboratory
    lab_name = Column(String(150), nullable=True)
    lab_report = Column(String(80), nullable=True)
    note = Column(String(500), nullable=True)
    value = Column(MONEY, nullable=False, default=0)  # of what was accepted, with tax
    gst = Column(MONEY, nullable=False, default=0)
    penalty = Column(MONEY, nullable=False, default=0)
    late_days = Column(Integer, nullable=False, default=0)
    sent_back_on = Column(Date, nullable=True)
    sent_back_note = Column(String(300), nullable=True)
    cancel_reason = Column(String(500), nullable=True)
    client_key = Column(String(60), nullable=True, index=True)


class InvReceiptLine(Base):
    __tablename__ = "inv_receipt_lines"

    id = _pk()
    tenant_id = _tenant()
    receipt_id = Column(String(36), ForeignKey("inv_receipts.id"), nullable=False, index=True)
    order_line_id = Column(String(36), ForeignKey("inv_order_lines.id"), nullable=False, index=True)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False, index=True)
    challan_qty = Column(QTY, nullable=False)
    counted = Column(QTY, nullable=False)
    extra = Column(QTY, nullable=False, default=0)  # more than was ordered: goes back
    accepted = Column(QTY, nullable=False, default=0)
    rejected = Column(QTY, nullable=False, default=0)
    reject_reason = Column(String(300), nullable=True)
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    bin_id = Column(String(36), nullable=False, default="")
    value = Column(MONEY, nullable=False, default=0)
    penalty = Column(MONEY, nullable=False, default=0)
