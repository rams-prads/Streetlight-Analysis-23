"""
What Finance reads from the modules that bill and collect (I-09): their subledger entries, balances, receipts, day-end
closings and bank deposits, and the switch that lets their money flow into the books. Finance never edits a module's money
records; the one thing it writes there is the bank deposit it prepares or confirms (FIN-F10) on verified closings.
"""
import datetime
import json
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.bpm.money import book as bpm_book
from app.api.v1.fnc.money import book as fnc_book
from app.api.v1.ptx import common as ptx_common
from app.api.v1.tpl import common as tpl_common
from app.api.v1.trl import common as trl_common
from app.api.v1.uch import common as uch_common
from app.api.v1.water import common as water_common
from app.core.module_kit import not_found, today
from app.core.ptx_calc import money
from app.db.bpm_models import BpmApplication
from app.db.fin_models import FinSourceLink
from app.db.fnc_models import FncApplication
from app.db.ptx_models import PtxDayClose, PtxLedger, PtxProperty, PtxReceipt, PtxRemittance, PtxSetting
from app.db.tpl_models import TplCase, TplSetting
from app.db.tpl_money_models import TplDayClose, TplLedger, TplReceipt, TplRemittance
from app.db.trl_models import TrlDayClose, TrlEstablishment, TrlLedger, TrlReceipt, TrlRemittance, TrlSetting
from app.db.uch_models import UchDayClose, UchLedger, UchReceipt, UchRemittance, UchSetting, UchUser
from app.db.water_models import WaterConnection, WaterDayClose, WaterLedger, WaterReceipt, WaterRemittance, WaterSetting


class Module:
    def __init__(self, code: str, name: str, common, ledger, receipt, day_close, remittance, setting, owner_model, owner_column,
                 owner_number, prefix: str, owner_key=None):
        self.code, self.name, self.common = code, name, common
        self.ledger, self.receipt, self.day_close, self.remittance, self.setting = ledger, receipt, day_close, remittance, setting
        self.owner_model, self.owner_column, self.owner_number, self.prefix = owner_model, owner_column, owner_number, prefix
        self.owner_key = owner_model.id if owner_key is None else owner_key  # what owner_column points at

    @property
    def ledger_type(self) -> str:
        return f"{self.code}_LEDGER"

    @property
    def remit_type(self) -> str:
        return f"{self.code}_REMIT"

    # ---- the switch (PT-IR-06, WB-IR-08) ---------------------------------------------------------------------
    async def linked(self, db: AsyncSession, tenant_id: str) -> bool:
        links = await self.common.get_setting(db, tenant_id, "integrationLinks")
        return bool((links.get("I-09") or {}).get("enabled"))

    async def set_link(self, db: AsyncSession, tenant_id: str, enabled: bool, actor: str) -> None:
        defaults = json.loads(json.dumps(self.common.DEFAULT_SETTINGS["integrationLinks"]))
        links = {**defaults, **await self.common.get_setting(db, tenant_id, "integrationLinks")}
        links["I-09"] = {**links.get("I-09", {}), "enabled": enabled}
        if self.setting is None:  # Building Permissions and Fire NOC keep plain settings, without a history of their own
            await self.common.save_setting(db, tenant_id, "integrationLinks", links)
            return
        db.add(self.setting(tenant_id=tenant_id, key="integrationLinks", value_json=json.dumps(links), effective_from=today(),
                            reason=f"Link to Finance switched {'on' if enabled else 'off'} from Finance", created_by=actor))

    async def account_codes(self, db: AsyncSession, tenant_id: str) -> Dict[str, str]:
        """component -> the module's own account code, as its settings have them today."""
        return await self.common.get_setting(db, tenant_id, "accountHeads")

    # ---- entries ------------------------------------------------------------------------------------------------
    def _unposted(self, tenant_id: str):
        return ~exists().where(FinSourceLink.tenant_id == tenant_id, FinSourceLink.source_type == self.ledger_type,
                               FinSourceLink.source_id == self.ledger.id)

    async def pending_entries(self, db: AsyncSession, tenant_id: str, begin: datetime.date, upto: datetime.date) -> List[Dict]:
        """Module entries from the date the books begin that have not reached them yet, oldest first."""
        L = self.ledger
        stmt = (select(L, self.owner_number)
                .outerjoin(self.owner_model, self.owner_key == self.owner_column)
                .where(L.tenant_id == tenant_id, L.entry_date >= begin, L.entry_date <= upto, self._unposted(tenant_id))
                .order_by(L.entry_date, L.created_at, L.id))
        out = []
        for row, number in (await db.execute(stmt)).all():
            out.append({"source_id": row.id, "entry_date": row.entry_date, "txn_type": row.txn_type, "component": row.component,
                        "bucket": row.bucket, "account_head": row.account_head, "amount": money(row.amount),
                        "payment_mode": row.payment_mode, "ward_id": row.ward_id, "receipt_id": row.receipt_id,
                        "is_reversal": row.is_reversal, "reference": row.reference_no,
                        "description": " · ".join(x for x in (number, row.narration) if x)})
        return out

    async def pending_count(self, db: AsyncSession, tenant_id: str, begin: datetime.date) -> int:
        L = self.ledger
        return await db.scalar(select(func.count(L.id)).where(L.tenant_id == tenant_id, L.entry_date >= begin, L.entry_date <= today(),
                                                              self._unposted(tenant_id))) or 0

    async def bucket_balances(self, db: AsyncSession, tenant_id: str, *, before: Optional[datetime.date] = None,
                              unposted_from: Optional[datetime.date] = None) -> Dict[str, Decimal]:
        """What the module's own subledger holds, by bucket: up to today, or before a date, or only what waits to be posted."""
        L = self.ledger
        conditions = [L.tenant_id == tenant_id, L.entry_date <= today()]
        if before:
            conditions.append(L.entry_date < before)
        if unposted_from:
            conditions += [L.entry_date >= unposted_from, self._unposted(tenant_id)]
        rows = (await db.execute(select(L.bucket, func.coalesce(func.sum(L.amount), 0)).where(*conditions).group_by(L.bucket))).all()
        return {bucket: money(total) for bucket, total in rows}

    # ---- receipts, day-end closings and deposits at the bank ----------------------------------------------------
    async def receipts_of_closes(self, db: AsyncSession, tenant_id: str, close_ids: List[str]) -> List[Any]:
        R = self.receipt
        return list((await db.execute(select(R).where(R.tenant_id == tenant_id, R.day_close_id.in_(close_ids or [""]),
                                                      R.status != "CANCELLED"))).scalars().all())

    def online_receipts(self, tenant_id: str):
        """Money paid by UPI, card or online: it waits with the payment gateway until a settlement brings it to the bank."""
        R = self.receipt
        return select(R).where(R.tenant_id == tenant_id, R.status == "VALID", R.payment_mode.notin_(["CASH", "CHEQUE", "DD"]))

    async def remittance_row(self, db: AsyncSession, tenant_id: str, remittance_id: str):
        M = self.remittance
        row = await db.scalar(select(M).where(M.tenant_id == tenant_id, M.id == remittance_id).with_for_update())
        if row is None:
            raise not_found("This bank deposit was not found.")
        return row

    async def next_remittance_no(self, db: AsyncSession, tenant_id: str) -> str:
        return await self.common.new_doc_no(db, tenant_id, self.prefix, "remittance")


MODULES: Dict[str, Module] = {
    "PTX": Module("PTX", "Property Tax", ptx_common, PtxLedger, PtxReceipt, PtxDayClose, PtxRemittance, PtxSetting, PtxProperty,
                  PtxLedger.property_id, PtxProperty.upin, "PRM"),
    "WTR": Module("WTR", "Water", water_common, WaterLedger, WaterReceipt, WaterDayClose, WaterRemittance, WaterSetting, WaterConnection,
                  WaterLedger.connection_id, WaterConnection.consumer_no, "WRM"),
    "TRL": Module("TRL", "Trade Licences", trl_common, TrlLedger, TrlReceipt, TrlDayClose, TrlRemittance, TrlSetting, TrlEstablishment,
                  TrlLedger.establishment_id, TrlEstablishment.licence_no, "TRM"),
    "UCH": Module("UCH", "User Charges", uch_common, UchLedger, UchReceipt, UchDayClose, UchRemittance, UchSetting, UchUser,
                  UchLedger.user_id, UchUser.user_no, "URM"),
    "TPL": Module("TPL", "Town Planning", tpl_common, TplLedger, TplReceipt, TplDayClose, TplRemittance, TplSetting, TplCase,
                  TplLedger.ref_no, TplCase.case_no, "TRE", owner_key=TplCase.case_no),
    **{b.code: Module(b.code, b.name, b, b.ledger, b.receipt, b.day_close, b.remittance, None, app, b.ledger.ref_no, app.app_no, f"{b.code}D", owner_key=app.app_no)
       for b, app in ((bpm_book, BpmApplication), (fnc_book, FncApplication))},
}


def module_of(code: str) -> Module:
    module = MODULES.get((code or "").upper())
    if module is None:
        raise not_found(f"Finance receives money from {', '.join(m.name for m in MODULES.values())}.")
    return module


def close_ids_of(remittance) -> List[str]:
    return json.loads(remittance.close_ids_json or "[]")

