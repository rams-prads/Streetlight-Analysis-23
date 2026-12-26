"""
The codes a voucher line carries besides account and function (FIN-FR-001): functionary, ward, and the office whose accounts it
belongs to. The office is settled when the line is written: the one named, else the office that keeps the cash or bank account,
else the office of the ward, else head office.

What an office owes the others is never entered by hand. Every voucher balances, so whatever one office's lines are out by, the
other offices' lines are out by the opposite amount. That difference is the office's account with the others, and it adds up to
nothing across the city: consolidation cannot leave a balance behind.
"""
import datetime
from decimal import Decimal
from typing import Dict, List, NamedTuple, Optional, Sequence

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.module_kit import bad_request
from app.core.ptx_calc import money
from app.db.fin_models import FinAccountHead, FinVoucher, FinVoucherLine
from app.db.fin_office_models import FinFunctionary, FinLineCode, FinOffice, FinOfficeAccount, FinOfficeWard
from .common import get_setting

ZERO = Decimal("0.00")


class Offices(NamedTuple):
    since: Optional[datetime.date]
    by_id: Dict[str, FinOffice]
    ward: Dict[str, str]
    account: Dict[str, str]

    @property
    def head(self) -> Optional[FinOffice]:
        return next((o for o in self.by_id.values() if o.is_head), None)

    def used_on(self, day: datetime.date) -> bool:
        return self.since is not None and day >= self.since

    def of_line(self, head_id: str, ward_id: Optional[str], day: datetime.date) -> Optional[str]:
        """The office of a line nobody named one for; None is head office."""
        if not self.used_on(day):
            return None
        found = self.account.get(head_id) or self.ward.get(ward_id or "")
        return found if found and not self.by_id[found].is_head else None


async def offices(db: AsyncSession, tenant_id: str) -> Offices:
    rules = await get_setting(db, tenant_id, "codes.rules")
    since = datetime.date.fromisoformat(rules["officesFrom"]) if rules.get("officesFrom") else None
    if since is None:
        return Offices(None, {}, {}, {})

    async def rows(model):
        return (await db.execute(select(model).where(model.tenant_id == tenant_id))).scalars().all()

    return Offices(since, {o.id: o for o in await rows(FinOffice)}, {w.ward_id: w.office_id for w in await rows(FinOfficeWard)},
                   {a.account_head_id: a.office_id for a in await rows(FinOfficeAccount)})


async def settle_codes(db: AsyncSession, tenant_id: str, lines: Sequence[Dict], day: datetime.date) -> List[Dict]:
    """The lines with their functionary checked and their office decided. Lines copied from another voucher keep what it had."""
    known = await offices(db, tenant_id)
    wanted = {x.get("functionary_id") for x in lines if x.get("functionary_id")}
    functionaries = set() if not wanted else set((await db.execute(select(FinFunctionary.id).where(
        FinFunctionary.tenant_id == tenant_id, FinFunctionary.id.in_(wanted)))).scalars().all())
    out = []
    for number, x in enumerate(lines, start=1):
        if x.get("functionary_id") and x["functionary_id"] not in functionaries:
            raise bad_request(f"Line {number}: that functionary was not found.")
        office = x.get("office_id")
        if x.get("coded"):
            pass
        elif office:
            if not known.used_on(day):
                raise bad_request("Office accounts are not kept for that date. Set the start date under Setup, Offices and functionaries.")
            if office not in known.by_id:
                raise bad_request(f"Line {number}: that office was not found.")
            office = None if known.by_id[office].is_head else office
        else:
            office = known.of_line(x["account_head_id"], x.get("ward_id"), day)
        out.append({**x, "functionary_id": x.get("functionary_id") or None, "office_id": office})
    return out


async def check_rules(db: AsyncSession, tenant_id: str, lines: Sequence[Dict]) -> None:
    """What the city asks of a voucher typed by a person: codes in use, and the ones it made compulsory on income and spending."""
    rules = await get_setting(db, tenant_id, "codes.rules")
    heads = {h.id: h for h in (await db.execute(select(FinAccountHead).where(
        FinAccountHead.tenant_id == tenant_id, FinAccountHead.id.in_({x["account_head_id"] for x in lines})))).scalars().all()}

    async def closed(model, key: str):
        ids = {x.get(key) for x in lines if x.get(key)}
        return set() if not ids else set((await db.execute(select(model.id).where(
            model.tenant_id == tenant_id, model.id.in_(ids), model.is_active.is_(False)))).scalars().all())

    shut_people, shut_offices = await closed(FinFunctionary, "functionary_id"), await closed(FinOffice, "office_id")
    for number, x in enumerate(lines, start=1):
        if x.get("functionary_id") in shut_people:
            raise bad_request(f"Line {number}: choose a functionary that is in use.")
        if x.get("office_id") in shut_offices:
            raise bad_request(f"Line {number}: choose an office that is in use.")
        head = heads.get(x["account_head_id"])
        if head is None or head.head_type not in ("INCOME", "EXPENSE"):
            continue
        if rules["functionary"] == "REQUIRED" and not x.get("functionary_id"):
            raise bad_request(f"Line {number}: choose the functionary who answers for this money.")
        if rules["ward"] == "REQUIRED" and not x.get("ward_id"):
            raise bad_request(f"Line {number}: choose the ward this money is for.")


def line_code(tenant_id: str, voucher_id: str, line_id: str, line: Dict) -> Optional[FinLineCode]:
    if not line.get("functionary_id") and not line.get("office_id"):
        return None
    return FinLineCode(tenant_id=tenant_id, voucher_id=voucher_id, voucher_line_id=line_id, functionary_id=line.get("functionary_id"),
                       office_id=line.get("office_id"))


def in_office(office: Optional[FinOffice]) -> List:
    """The conditions that keep only one office's lines; none for the whole city."""
    if office is None:
        return []
    code = exists().where(FinLineCode.voucher_line_id == FinVoucherLine.id)
    return [~code.where(FinLineCode.office_id.isnot(None))] if office.is_head else [code.where(FinLineCode.office_id == office.id)]


async def office_of(db: AsyncSession, tenant_id: str, office_id: Optional[str]) -> Optional[FinOffice]:
    if not office_id:
        return None
    row = await db.scalar(select(FinOffice).where(FinOffice.tenant_id == tenant_id, FinOffice.id == office_id))
    if row is None:
        raise bad_request("Choose an office.")
    return row


async def by_office(db: AsyncSession, tenant_id: str, *conditions) -> List:
    """(office id or None for head office, account id, debits less credits) over posted lines."""
    rows = await db.execute(
        select(FinLineCode.office_id, FinVoucherLine.account_head_id, func.sum(FinVoucherLine.debit - FinVoucherLine.credit))
        .select_from(FinVoucherLine).join(FinVoucher, FinVoucher.id == FinVoucherLine.voucher_id)
        .outerjoin(FinLineCode, FinLineCode.voucher_line_id == FinVoucherLine.id)
        .where(FinVoucherLine.tenant_id == tenant_id, FinVoucher.status == "POSTED", *conditions)
        .group_by(FinLineCode.office_id, FinVoucherLine.account_head_id))
    return [(office, head, money(net or 0)) for office, head, net in rows.all()]
