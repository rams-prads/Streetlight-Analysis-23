"""
Looking after what the stores hold (SRS INV-FR-011, 012, 013, 015, 016): vehicles and the fuel they are given, workers with their safety gear, tools that are
lent and returned, counts, and disposal. Expiry (INV-FR-014) needs no table of its own: a lot carries its last day in inv_stock.

Payroll and HR will own the workers once it is built (I-15); until then they are kept here. A vehicle of the water section points at its own record there.
"""
from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint

from app.db.session import Base

from .inv_models import MONEY, QTY, _at, _by, _pk, _tenant

RUN = Numeric(12, 1)  # kilometres or hours


# ---- vehicles and fuel ------------------------------------------------------------------------------------------------

class InvVehicle(Base):
    """A vehicle or machine that is given fuel (INV-FR-011)."""
    __tablename__ = "inv_vehicles"
    __table_args__ = (UniqueConstraint("tenant_id", "reg_no", name="uq_inv_vehicle_reg"),)

    id = _pk()
    tenant_id = _tenant()
    reg_no = Column(String(20), nullable=False)
    name = Column(String(120), nullable=False)
    kind = Column(String(20), nullable=False)
    department = Column(String(20), nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)  # the fuel it takes
    meter = Column(String(5), nullable=False, default="KM")  # KM, HOURS
    normal = Column(Numeric(8, 2), nullable=False)  # what a litre normally does: kilometres, or hours
    tank_litres = Column(QTY, nullable=False)
    card_no = Column(String(40), nullable=True)
    month_limit = Column(QTY, nullable=True)  # litres a month
    driver = Column(String(150), nullable=True)
    water_vehicle_id = Column(String(36), nullable=True, index=True)  # the same vehicle in Water, whose trips are followed (E-15)
    is_active = Column(Boolean, nullable=False, default=True)
    added_by = _by()
    added_at = _at()


class InvFuelFill(Base):
    """Fuel given to one vehicle, and what it did since the time before."""
    __tablename__ = "inv_fuel_fills"
    __table_args__ = (UniqueConstraint("tenant_id", "fill_no", name="uq_inv_fill_no"), Index("ix_inv_fill_vehicle", "vehicle_id", "filled_on"), Index("ix_inv_fill_state", "tenant_id", "state"),
                      UniqueConstraint("tenant_id", "coupon_no", name="uq_inv_fill_coupon"))

    id = _pk()
    tenant_id = _tenant()
    fill_no = Column(String(40), nullable=False)
    vehicle_id = Column(String(36), ForeignKey("inv_vehicles.id"), nullable=False)
    number = Column(Integer, nullable=False)  # of this vehicle, in order
    filled_on = Column(Date, nullable=False)
    how = Column(String(6), nullable=False)  # CARD, COUPON, STORE
    coupon_no = Column(String(40), nullable=True)
    slip_no = Column(String(40), nullable=True)  # the pump's bill, for a card
    pump = Column(String(150), nullable=True)
    store_id = Column(String(36), nullable=True)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    litres = Column(QTY, nullable=False)
    amount = Column(MONEY, nullable=False, default=0)
    full_tank = Column(Boolean, nullable=False, default=True)
    reading = Column(RUN, nullable=True)  # None: the meter does not work
    new_meter = Column(Boolean, nullable=False, default=False)  # the meter was changed, so it starts afresh
    run = Column(RUN, nullable=True)  # since the last full tank
    burnt = Column(QTY, nullable=True)  # litres since the last full tank, this fill included
    tracked_km = Column(RUN, nullable=True)  # what its followed trips come to over the same days
    per_litre = Column(Numeric(8, 2), nullable=True)
    off_percent = Column(Numeric(7, 1), nullable=True)  # more fuel than normal, in percent; a minus is less
    odd_json = Column(Text, nullable=False, default="[]")  # what does not look right, in words
    state = Column(String(6), nullable=False, default="FINE")  # FINE, ODD, LOOKED
    outcome = Column(String(10), nullable=True)  # EXPLAINED, REPAIR, RECOVER
    looked_note = Column(String(500), nullable=True)
    looked_by = Column(String(150), nullable=True)
    looked_at = Column(DateTime, nullable=True)
    driver = Column(String(150), nullable=True)
    client_key = Column(String(60), nullable=True, index=True)
    given_by = _by()
    given_at = _at()


# ---- workers, safety gear and tools ---------------------------------------------------------------------------------------

class InvWorker(Base):
    """Somebody who is given safety gear or tools (INV-FR-012, 016)."""
    __tablename__ = "inv_workers"
    __table_args__ = (UniqueConstraint("tenant_id", "worker_no", name="uq_inv_worker_no"), Index("ix_inv_worker_department", "tenant_id", "department"))

    id = _pk()
    tenant_id = _tenant()
    worker_no = Column(String(30), nullable=False)
    name = Column(String(150), nullable=False)
    kind = Column(String(20), nullable=True)  # what gear they are due; None: none of their own
    department = Column(String(20), nullable=False)
    ward_id = Column(String(36), nullable=True)
    mobile = Column(String(15), nullable=True)
    sizes = Column(String(100), nullable=True)
    username = Column(String(150), nullable=True, index=True)  # when they also sign in
    joined_on = Column(Date, nullable=False)
    left_on = Column(Date, nullable=True)
    added_by = _by()
    added_at = _at()


class InvGearIssue(Base):
    """One item of safety gear or uniform given to a worker. The rows of one visit share a number."""
    __tablename__ = "inv_gear_issues"
    __table_args__ = (Index("ix_inv_gear_no", "tenant_id", "gear_no"), Index("ix_inv_gear_worker", "worker_id", "item_id"))

    id = _pk()
    tenant_id = _tenant()
    gear_no = Column(String(40), nullable=False)
    worker_id = Column(String(36), ForeignKey("inv_workers.id"), nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    store_id = Column(String(36), ForeignKey("inv_stores.id"), nullable=False)
    quantity = Column(QTY, nullable=False)
    value = Column(MONEY, nullable=False, default=0)
    given_on = Column(Date, nullable=False)
    due_again_on = Column(Date, nullable=False)
    early_because = Column(String(300), nullable=True)  # before it was due, or more than is due
    client_key = Column(String(60), nullable=True, index=True)
    given_by = _by()
    given_at = _at()


class InvTool(Base):
    """One tool with a number of its own (INV-FR-016). Its worth stays in the store's stock, under the state TOOL, until it is written off."""
    __tablename__ = "inv_tools"
    __table_args__ = (UniqueConstraint("tenant_id", "tool_no", name="uq_inv_tool_no"), Index("ix_inv_tool_state", "tenant_id", "state"), Index("ix_inv_tool_item", "tenant_id", "item_id"))

    id = _pk()
    tenant_id = _tenant()
    tool_no = Column(String(40), nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    store_id = Column(String(36), ForeignKey("inv_stores.id"), nullable=False)
    bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    serial_no = Column(String(60), nullable=True)
    price = Column(MONEY, nullable=False, default=0)  # what a new one cost, for recovery
    state = Column(String(6), nullable=False, default="IN")  # IN, OUT, REPAIR, LOST (waits for a decision), GONE
    condition = Column(String(300), nullable=True)
    seen_on = Column(Date, nullable=True)  # when it was last checked, lent or returned
    seen_by = Column(String(150), nullable=True)
    added_by = _by()
    added_at = _at()


class InvToolLoan(Base):
    """Who has a tool, and since when."""
    __tablename__ = "inv_tool_loans"
    __table_args__ = (UniqueConstraint("tenant_id", "loan_no", name="uq_inv_loan_no"), Index("ix_inv_loan_worker", "worker_id"), Index("ix_inv_loan_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    loan_no = Column(String(40), nullable=False)
    tool_id = Column(String(36), ForeignKey("inv_tools.id"), nullable=False, index=True)
    worker_id = Column(String(36), ForeignKey("inv_workers.id"), nullable=False)
    job_ref = Column(String(250), nullable=True)
    lent_on = Column(Date, nullable=False)
    due_on = Column(Date, nullable=False)
    lent_by = _by()
    returned_on = Column(Date, nullable=True)
    returned_to = Column(String(150), nullable=True)
    damaged = Column(Boolean, nullable=False, default=False)
    note = Column(String(500), nullable=True)
    state = Column(String(4), nullable=False, default="OUT")  # OUT, BACK, LOST
    recover = Column(MONEY, nullable=False, default=0)
    recovered_on = Column(Date, nullable=True)
    recovered_how = Column(String(8), nullable=True)  # PAY, CASH, WAIVED
    recovered_ref = Column(String(300), nullable=True)
    recovered_by = Column(String(150), nullable=True)


# ---- counts ---------------------------------------------------------------------------------------------------------------

class InvCount(Base):
    """A count of what really lies in a store (INV-FR-013)."""
    __tablename__ = "inv_counts"
    __table_args__ = (UniqueConstraint("tenant_id", "count_no", name="uq_inv_count_no"), Index("ix_inv_count_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    count_no = Column(String(40), nullable=False)
    kind = Column(String(6), nullable=False)  # YEARLY, CYCLE, SPOT
    store_id = Column(String(36), ForeignKey("inv_stores.id"), nullable=False)
    what = Column(String(200), nullable=False)
    due_on = Column(Date, nullable=False)
    counter = Column(String(150), nullable=True)  # None: whoever counts in this store
    state = Column(String(8), nullable=False, default="OPEN")  # OPEN, COUNTED, SETTLING, DONE, STOPPED
    planned_by = _by()
    planned_at = _at()
    handed_in_by = Column(String(150), nullable=True)
    handed_in_at = Column(DateTime, nullable=True)
    done_at = Column(DateTime, nullable=True)
    stop_reason = Column(String(500), nullable=True)


class InvCountLine(Base):
    """One item on one shelf. What is recorded is read at the moment it is counted, so stock given out before or after does not show as a difference."""
    __tablename__ = "inv_count_lines"
    __table_args__ = (Index("ix_inv_count_line_item", "tenant_id", "item_id", "store_id"),)

    id = _pk()
    tenant_id = _tenant()
    count_id = Column(String(36), ForeignKey("inv_counts.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=False)
    store_id = Column(String(36), nullable=False)
    bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    from_state = Column(String(6), nullable=False, default="GOOD")
    found_extra = Column(Boolean, nullable=False, default=False)  # not on the list: the counter found it
    counted = Column(QTY, nullable=True)
    recorded = Column(QTY, nullable=True)
    difference = Column(QTY, nullable=True)
    est_value = Column(MONEY, nullable=False, default=0)
    counted_by = Column(String(150), nullable=True)
    counted_at = Column(DateTime, nullable=True)
    times = Column(Integer, nullable=False, default=0)  # how often it was counted
    note = Column(String(300), nullable=True)
    reason = Column(String(500), nullable=True)
    correction_no = Column(String(40), nullable=True)


# ---- disposal -------------------------------------------------------------------------------------------------------------

class InvDisposal(Base):
    """Things no longer of use, from the proposal to the day they leave (INV-FR-015)."""
    __tablename__ = "inv_disposals"
    __table_args__ = (UniqueConstraint("tenant_id", "disposal_no", name="uq_inv_disposal_no"), Index("ix_inv_disposal_state", "tenant_id", "state"))

    id = _pk()
    tenant_id = _tenant()
    disposal_no = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    why = Column(String(12), nullable=False)  # SURPLUS, WORN_OUT, OBSOLETE, SCRAP, EXPIRED
    reason = Column(String(1000), nullable=False)
    way = Column(String(8), nullable=False)  # AUCTION, RECYCLER, DESTROY
    state = Column(String(8), nullable=False, default="ASKED")  # ASKED, APPROVED, SOLD, DONE, REFUSED, STOPPED
    asked_by = _by()
    asked_at = _at()
    board_json = Column(Text, nullable=False, default="[]")
    met_on = Column(Date, nullable=True)
    decided_by = Column(String(150), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decide_note = Column(String(1000), nullable=True)
    sale_ref = Column(String(80), nullable=True)  # the auction's number, or the recycler's order
    sold_on = Column(Date, nullable=True)
    buyer = Column(String(200), nullable=True)
    buyer_permit = Column(String(80), nullable=True)  # the recycler's authorisation
    permit_until = Column(Date, nullable=True)
    amount = Column(MONEY, nullable=False, default=0)
    sold_by = Column(String(150), nullable=True)
    paid_ref = Column(String(80), nullable=True)
    paid_on = Column(Date, nullable=True)
    left_on = Column(Date, nullable=True)
    vehicle_no = Column(String(20), nullable=True)
    certificate_no = Column(String(80), nullable=True)
    voucher_id = Column(String(36), nullable=True)  # the sale of stock; an asset has its own
    done_by = Column(String(150), nullable=True)
    done_at = Column(DateTime, nullable=True)
    stop_reason = Column(String(500), nullable=True)


class InvDisposalLine(Base):
    """Stock out of a store, or an asset in Finance's register."""
    __tablename__ = "inv_disposal_lines"

    id = _pk()
    tenant_id = _tenant()
    disposal_id = Column(String(36), ForeignKey("inv_disposals.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    item_id = Column(String(36), ForeignKey("inv_items.id"), nullable=True)
    store_id = Column(String(36), nullable=True)
    bin_id = Column(String(36), nullable=False, default="")
    lot_no = Column(String(40), nullable=False, default="")
    expires_on = Column(Date, nullable=True)
    tool_no = Column(String(40), nullable=True)
    was = Column(String(6), nullable=False, default="")  # how the stock or tool stood before, in case it goes back
    asset_id = Column(String(36), nullable=True, index=True)
    asset_no = Column(String(20), nullable=True)
    name = Column(String(200), nullable=False)
    unit = Column(String(20), nullable=True)
    quantity = Column(QTY, nullable=False, default=1)
    book_value = Column(MONEY, nullable=False, default=0)  # when proposed
    reserve = Column(MONEY, nullable=False, default=0)  # the least it may go for
    sold_for = Column(MONEY, nullable=False, default=0)
    cost = Column(MONEY, nullable=True)  # what the stock was worth when it left
    voucher_id = Column(String(36), nullable=True)
