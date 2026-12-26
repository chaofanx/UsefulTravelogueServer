"""分账业务逻辑（全程使用 Decimal 分精度运算，支持均分/按金额/按份数/按比例/公费池）。"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.bill import Bill
from app.models.member import BookMember
from app.models.pool_contribution import PoolContribution
from app.models.settlement_record import SettlementRecord
from app.services.book_service import ensure_book_unlocked
from app.services.member_identity import (
    bill_participant_ids,
    bill_payer_id,
    unique_name_map,
)

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
SPLIT_TYPES = {"equal", "exact", "shares", "percentage", "pool"}


def _to_decimal(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(CENT, rounding=ROUND_HALF_UP)


def split_equal_cents(amount: Decimal, participant_ids: list[int]) -> dict[int, Decimal]:
    """将金额按分精确均分给参与人，余数分按排序后的成员 ID 依次分配，保证总和严格等于 amount。"""
    if not participant_ids:
        return {}
    ordered = sorted(dict.fromkeys(participant_ids))
    total_cents = int((_to_decimal(amount) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    base_cents, remainder = divmod(total_cents, len(ordered))
    shares: dict[int, Decimal] = {}
    for idx, pid in enumerate(ordered):
        cents = base_cents + (1 if idx < remainder else 0)
        shares[pid] = (Decimal(cents) / Decimal(100)).quantize(CENT)
    return shares


def split_weighted_cents(
    amount: Decimal, weights: dict[int, Decimal]
) -> dict[int, Decimal]:
    """按权重（份数/百分比）使用最大余数法（Hamilton）精确分配到分，保证总和严格等于 amount。"""
    positive = {pid: Decimal(str(w)) for pid, w in weights.items() if Decimal(str(w)) > 0}
    total_weight = sum(positive.values(), Decimal("0"))
    if not positive or total_weight <= 0:
        return {}

    total_cents = int((_to_decimal(amount) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    quotas: list[tuple[int, int, Decimal]] = []
    floor_sum = 0
    for pid in sorted(positive.keys()):
        exact = Decimal(total_cents) * positive[pid] / total_weight
        floored = int(exact)
        quotas.append((pid, floored, exact - Decimal(floored)))
        floor_sum += floored

    remaining = total_cents - floor_sum
    # 按小数余数降序、成员 ID 升序补发余数分
    by_rem = sorted(quotas, key=lambda x: (-x[2], x[0]))
    bonus = {pid for pid, _, _ in by_rem[:remaining]}

    return {
        pid: (Decimal(floored + (1 if pid in bonus else 0)) / Decimal(100)).quantize(CENT)
        for pid, floored, _ in quotas
    }


def compute_bill_shares(
    bill: Bill, members: list[BookMember], name_map: dict[str, int]
) -> dict[int, Decimal]:
    """根据账单 split_type 与 split_details 计算每个成员应分摊金额。"""
    amt = _to_decimal(bill.amount)
    split_type = getattr(bill, "split_type", "equal") or "equal"
    details = getattr(bill, "split_details", None) or {}
    valid_ids = {m.id for m in members}

    if split_type == "exact" and details:
        parsed: dict[int, Decimal] = {}
        for k, v in details.items():
            try:
                pid = int(k)
            except (TypeError, ValueError):
                continue
            dec_v = _to_decimal(v)
            if pid in valid_ids and dec_v > ZERO:
                parsed[pid] = dec_v
        if parsed:
            return parsed

    if split_type in ("shares", "percentage") and details:
        weights: dict[int, Decimal] = {}
        for k, v in details.items():
            try:
                pid = int(k)
            except (TypeError, ValueError):
                continue
            w = Decimal(str(v))
            if pid in valid_ids and w > 0:
                weights[pid] = w
        if weights:
            return split_weighted_cents(amt, weights)

    if split_type == "pool" and details:
        weights = {}
        for k, v in details.items():
            try:
                pid = int(k)
            except (TypeError, ValueError):
                continue
            w = Decimal(str(v))
            if pid in valid_ids and w > 0:
                weights[pid] = w
        if weights:
            return split_weighted_cents(amt, weights)

    participants = bill_participant_ids(bill, members, name_map)
    return split_equal_cents(amt, participants)


async def get_settlements(
    db: AsyncSession,
    book_id: int,
    mode: str = "smart",
) -> dict:
    """获取分账方案（smart 智能简化 / traditional 传统逐人）。"""
    if mode == "traditional":
        return await _traditional_settlement(db, book_id)
    return await _smart_settlement(db, book_id)


async def get_team_settlement(db: AsyncSession, book_id: int) -> dict:
    """获取团队总方案（简化版）。"""
    settlement = await _smart_settlement(db, book_id)

    transfers = []
    total_amount = ZERO
    for s in settlement["settlements"]:
        amt = _to_decimal(s["amount"])
        transfers.append({
            "from": s["from_user"]["nickname"],
            "to": s["to_user"]["nickname"],
            "amount": float(amt),
        })
        total_amount += amt

    return {
        "transfers": transfers,
        "total_transfers": len(transfers),
        "total_amount": float(total_amount.quantize(CENT)),
    }


def _member_info(m: BookMember) -> dict:
    return {
        "id": m.id,
        "member_id": m.id,
        "user_id": m.user_id,
        "nickname": m.nickname,
        "avatar": m.avatar or "",
        "avatar_color": m.avatar_color or "",
    }


async def _load_pool_contributions(
    db: AsyncSession, book_id: int
) -> list[PoolContribution]:
    return list(
        (
            await db.execute(
                select(PoolContribution).where(PoolContribution.book_id == book_id)
            )
        ).scalars().all()
    )


async def _smart_settlement(db: AsyncSession, book_id: int) -> dict:
    """智能简化分账：自动合并循环债务，兼容多模式分摊与公费池余额。"""
    bills, members = await _load_bills_and_members(db, book_id)
    records = await _load_records(db, book_id)
    contributions = await _load_pool_contributions(db, book_id)
    if not members:
        return {"mode": "smart", "description": "", "settlements": []}
    adjust = _record_adjustments(records)

    info = {m.id: _member_info(m) for m in members}
    name_map = unique_name_map(members)

    paid_map: dict[int, Decimal] = defaultdict(lambda: ZERO)
    owe_map: dict[int, Decimal] = defaultdict(lambda: ZERO)
    pool_deposited = ZERO
    pool_spent = ZERO

    for c in contributions:
        c_amt = _to_decimal(c.amount)
        paid_map[c.member_id] += c_amt
        pool_deposited += c_amt

    for b in bills:
        amt = _to_decimal(b.amount)
        if b.split_type == "pool":
            pool_spent += amt
        else:
            payer_id = bill_payer_id(b, name_map)
            if payer_id is not None:
                paid_map[payer_id] += amt
        for pid, share in compute_bill_shares(b, members, name_map).items():
            owe_map[pid] += share

    net_balances = []
    for m in members:
        net = paid_map[m.id] - owe_map[m.id] + adjust[m.id]
        if net != ZERO:
            net_balances.append({"member": info[m.id], "net": net.quantize(CENT)})

    # 公费池虚拟节点：余额为正代表公费池应退回给成员，为负代表成员需补齐公费池缺口
    pool_balance = (pool_deposited - pool_spent).quantize(CENT)
    if pool_balance != ZERO:
        pool_entity = {
            "id": 0,
            "member_id": 0,
            "user_id": None,
            "nickname": "公费池",
            "avatar": "",
            "avatar_color": "#4A90D9",
        }
        net_balances.append({"member": pool_entity, "net": (-pool_balance).quantize(CENT)})

    creditors = sorted([n for n in net_balances if n["net"] > ZERO], key=lambda x: -x["net"])
    debtors = sorted([n for n in net_balances if n["net"] < ZERO], key=lambda x: x["net"])

    settlements = []
    ci, di = 0, 0
    while ci < len(creditors) and di < len(debtors):
        credit_amount: Decimal = creditors[ci]["net"]
        debit_amount: Decimal = -debtors[di]["net"]
        transfer = min(credit_amount, debit_amount)

        settlements.append({
            "from_user": debtors[di]["member"],
            "to_user": creditors[ci]["member"],
            "amount": float(transfer.quantize(CENT)),
            "description": f"需转账给{creditors[ci]['member']['nickname']}",
        })

        creditors[ci]["net"] = (credit_amount - transfer).quantize(CENT)
        debtors[di]["net"] = (-debit_amount + transfer).quantize(CENT)

        if creditors[ci]["net"] == ZERO:
            ci += 1
        if debtors[di]["net"] == ZERO:
            di += 1

    return {
        "mode": "smart",
        "description": "自动合并转账链路，多人时最快分账",
        "settlements": settlements,
    }


async def _traditional_settlement(db: AsyncSession, book_id: int) -> dict:
    """传统逐人分账：按各账单分摊方式逐笔结算（跳过公费池账单）。"""
    bills, members = await _load_bills_and_members(db, book_id)
    records = await _load_records(db, book_id)
    if not members:
        return {"mode": "traditional", "description": "", "settlements": []}

    info = {m.id: _member_info(m) for m in members}
    name_map = unique_name_map(members)

    transfer_map: dict[tuple[int, int], Decimal] = defaultdict(lambda: ZERO)
    for bill in bills:
        if bill.split_type == "pool":
            continue
        payer_id = bill_payer_id(bill, name_map)
        if payer_id is None:
            continue
        for pid, share in compute_bill_shares(bill, members, name_map).items():
            if pid != payer_id:
                transfer_map[(pid, payer_id)] += share

    for r in records:
        transfer_map[(r.from_member_id, r.to_member_id)] -= _to_decimal(r.amount)

    settlements = []
    for (from_id, to_id), amount in transfer_map.items():
        if amount > ZERO and from_id in info and to_id in info:
            settlements.append({
                "from_user": info[from_id],
                "to_user": info[to_id],
                "amount": float(amount.quantize(CENT)),
                "description": f"需转账给{info[to_id]['nickname']}",
            })

    return {
        "mode": "traditional",
        "description": "每笔账单按分摊规则逐人结算",
        "settlements": settlements,
    }


async def _load_bills_and_members(
    db: AsyncSession, book_id: int
) -> tuple[list[Bill], list[BookMember]]:
    """加载参与分账的账单和全部成员数据（含已软删除成员以保留历史账务）。"""
    bill_result = await db.execute(
        select(Bill).where(
            Bill.book_id == book_id,
            Bill.exclude_from_split.is_(False),
        )
    )
    bills = list(bill_result.scalars().all())

    member_result = await db.execute(
        select(BookMember).where(BookMember.book_id == book_id).order_by(BookMember.id)
    )
    members = list(member_result.scalars().all())

    return bills, members


async def _load_records(db: AsyncSession, book_id: int) -> list[SettlementRecord]:
    """加载账本的全部结算记录。"""
    result = await db.execute(
        select(SettlementRecord).where(SettlementRecord.book_id == book_id)
    )
    return list(result.scalars().all())


def _record_adjustments(records: list[SettlementRecord]) -> dict[int, Decimal]:
    """按成员 ID 汇总结算记录对净余额的影响。"""
    adjust: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for r in records:
        amt = _to_decimal(r.amount)
        adjust[r.from_member_id] += amt
        adjust[r.to_member_id] -= amt
    return adjust


def _format_record(r: SettlementRecord, name_map: dict[int, str]) -> dict:
    return {
        "id": r.id,
        "from_member_id": r.from_member_id,
        "to_member_id": r.to_member_id,
        "from_nickname": name_map.get(r.from_member_id, ""),
        "to_nickname": name_map.get(r.to_member_id, ""),
        "amount": float(_to_decimal(r.amount)),
        "created_at": r.created_at,
    }


async def _member_name_map(db: AsyncSession, book_id: int) -> dict[int, str]:
    result = await db.execute(
        select(BookMember.id, BookMember.nickname).where(BookMember.book_id == book_id)
    )
    return {row[0]: row[1] for row in result.all()}


async def list_records(db: AsyncSession, book_id: int) -> dict:
    """列出账本的结算记录，按时间倒序。"""
    result = await db.execute(
        select(SettlementRecord)
        .where(SettlementRecord.book_id == book_id)
        .order_by(SettlementRecord.id.desc())
    )
    name_map = await _member_name_map(db, book_id)
    return {"records": [_format_record(r, name_map) for r in result.scalars().all()]}


async def create_record(
    db: AsyncSession,
    book_id: int,
    from_member_id: int,
    to_member_id: int,
    amount: float,
    created_by: int | None = None,
) -> dict:
    """新增一条结算记录（from 已向 to 转账）。双方必须是该账本成员。"""
    await ensure_book_unlocked(db, book_id)
    if from_member_id == to_member_id:
        raise BadRequestError("付款人和收款人不能相同")
    name_map = await _member_name_map(db, book_id)
    if from_member_id not in name_map or to_member_id not in name_map:
        raise BadRequestError("成员不属于该账本")

    record = SettlementRecord(
        book_id=book_id,
        from_member_id=from_member_id,
        to_member_id=to_member_id,
        amount=_to_decimal(amount),
        created_by=created_by,
    )
    db.add(record)
    await db.flush()
    return _format_record(record, name_map)


async def delete_record(db: AsyncSession, book_id: int, record_id: int) -> None:
    """删除结算记录（撤销「已还款」）。"""
    await ensure_book_unlocked(db, book_id)
    result = await db.execute(
        select(SettlementRecord).where(
            SettlementRecord.id == record_id,
            SettlementRecord.book_id == book_id,
        )
    )
    record = result.scalar_one_or_none()
    if record is None:
        raise NotFoundError("结算记录不存在")
    await db.delete(record)
    await db.flush()
