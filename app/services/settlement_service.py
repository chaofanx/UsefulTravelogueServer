"""分账业务逻辑。

智能简化分账算法：
1. 计算每个成员的净余额（已付 - 应付）
2. 将成员分为债权方（净余额 > 0）和债务方（净余额 < 0）
3. 贪心匹配，减少转账链路
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.bill import Bill
from app.models.member import BookMember
from app.models.settlement_record import SettlementRecord
from app.services.member_identity import (
    bill_participant_ids,
    bill_payer_id,
    unique_name_map,
)


async def get_settlements(
    db: AsyncSession,
    book_id: int,
    mode: str = "smart",
) -> dict:
    """获取分账方案。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        mode: smart（智能简化）或 traditional（传统均分）。

    Returns:
        分账方案字典。
    """
    if mode == "traditional":
        return await _traditional_settlement(db, book_id)
    return await _smart_settlement(db, book_id)


async def get_team_settlement(db: AsyncSession, book_id: int) -> dict:
    """获取团队总方案（简化版）。"""
    settlement = await _smart_settlement(db, book_id)

    transfers = []
    total_amount = 0.0
    for s in settlement["settlements"]:
        transfers.append({
            "from": s["from_user"]["nickname"],
            "to": s["to_user"]["nickname"],
            "amount": s["amount"],
        })
        total_amount += s["amount"]

    return {
        "transfers": transfers,
        "total_transfers": len(transfers),
        "total_amount": round(total_amount, 2),
    }


def _member_info(m: BookMember) -> dict:
    return {
        "id": m.user_id or m.id,
        "member_id": m.id,
        "nickname": m.nickname,
        "avatar": m.avatar or "",
        "avatar_color": m.avatar_color or "",
    }


async def _smart_settlement(db: AsyncSession, book_id: int) -> dict:
    """智能简化分账：自动合并循环债务，最小化转账链路。

    算法：
    1. 按每笔账单的参与人（成员 ID）计算每人已付和应付
    2. 计算每个成员的净余额（已付 - 应付 + 已结算记录调整）
    3. 收款方（net > 0）和付款方（net < 0）分别排序
    4. 贪心匹配大额转账
    """
    bills, members = await _load_bills_and_members(db, book_id)
    records = await _load_records(db, book_id)
    if not members:
        return {"mode": "smart", "description": "", "settlements": []}
    adjust = _record_adjustments(records)

    info = {m.id: _member_info(m) for m in members}
    name_map = unique_name_map(members)

    paid_map: dict[int, float] = defaultdict(float)
    owe_map: dict[int, float] = defaultdict(float)
    for b in bills:
        payer_id = bill_payer_id(b, name_map)
        if payer_id is not None:
            paid_map[payer_id] += float(b.amount)
        participants = bill_participant_ids(b, members, name_map)
        if participants:
            share = float(b.amount) / len(participants)
            for p in participants:
                owe_map[p] += share

    # 计算净余额（正数=应收，负数=应付）
    net_balances = []
    for m in members:
        net = paid_map.get(m.id, 0.0) - owe_map.get(m.id, 0.0) + adjust.get(m.id, 0.0)
        if abs(net) > 0.01:  # 忽略极小金额
            net_balances.append({"member": info[m.id], "net": round(net, 2)})

    creditors = sorted([n for n in net_balances if n["net"] > 0], key=lambda x: -x["net"])
    debtors = sorted([n for n in net_balances if n["net"] < 0], key=lambda x: x["net"])

    # 贪心匹配
    settlements = []
    ci, di = 0, 0
    while ci < len(creditors) and di < len(debtors):
        credit_amount = creditors[ci]["net"]
        debit_amount = -debtors[di]["net"]
        transfer = min(credit_amount, debit_amount)

        settlements.append({
            "from_user": debtors[di]["member"],
            "to_user": creditors[ci]["member"],
            "amount": round(transfer, 2),
            "description": f"需转账给{creditors[ci]['member']['nickname']}",
        })

        creditors[ci]["net"] = round(credit_amount - transfer, 2)
        debtors[di]["net"] = round(-debit_amount + transfer, 2)

        if creditors[ci]["net"] < 0.01:
            ci += 1
        if abs(debtors[di]["net"]) < 0.01:
            di += 1

    return {
        "mode": "smart",
        "description": "自动合并转账链路，多人时最快分账",
        "settlements": settlements,
    }


async def _traditional_settlement(db: AsyncSession, book_id: int) -> dict:
    """传统逐人分账：每笔账单按参与人数均分。"""
    bills, members = await _load_bills_and_members(db, book_id)
    records = await _load_records(db, book_id)
    if not members:
        return {"mode": "traditional", "description": "", "settlements": []}

    info = {m.id: _member_info(m) for m in members}
    name_map = unique_name_map(members)

    # 对每笔账单，按参与人分摊，非付款人需向付款人转账
    transfer_map: dict[tuple[int, int], float] = defaultdict(float)  # (from, to) -> amount
    for bill in bills:
        payer_id = bill_payer_id(bill, name_map)
        if payer_id is None:
            continue
        participants = bill_participant_ids(bill, members, name_map)
        if not participants:
            continue
        share_per_person = float(bill.amount) / len(participants)
        for pid in participants:
            if pid != payer_id:
                transfer_map[(pid, payer_id)] += share_per_person

    # 扣除已记录的转账（反方向多还的部分不抵消其他方向，被 > 0.01 过滤）
    for r in records:
        transfer_map[(r.from_member_id, r.to_member_id)] -= float(r.amount)

    settlements = []
    for (from_id, to_id), amount in transfer_map.items():
        if amount > 0.01 and from_id in info and to_id in info:
            settlements.append({
                "from_user": info[from_id],
                "to_user": info[to_id],
                "amount": round(amount, 2),
                "description": f"需转账给{info[to_id]['nickname']}",
            })

    return {
        "mode": "traditional",
        "description": "每笔账单按参与人数均分",
        "settlements": settlements,
    }


async def _load_bills_and_members(
    db: AsyncSession, book_id: int
) -> tuple[list[Bill], list[BookMember]]:
    """加载参与分账的账单和成员数据（排除标记为不计入分账的账单）。"""
    bill_result = await db.execute(
        select(Bill).where(
            Bill.book_id == book_id,
            Bill.exclude_from_split.is_(False),
        )
    )
    bills = list(bill_result.scalars().all())

    member_result = await db.execute(
        select(BookMember).where(BookMember.book_id == book_id)
    )
    members = list(member_result.scalars().all())

    return bills, members


async def _load_records(db: AsyncSession, book_id: int) -> list[SettlementRecord]:
    """加载账本的全部结算记录。"""
    result = await db.execute(
        select(SettlementRecord).where(SettlementRecord.book_id == book_id)
    )
    return list(result.scalars().all())


def _record_adjustments(records: list[SettlementRecord]) -> dict[int, float]:
    """按成员 ID 汇总结算记录对净余额的影响。

    转出方已还款，净余额增加；收款方已收款，净余额减少。
    """
    adjust: dict[int, float] = defaultdict(float)
    for r in records:
        adjust[r.from_member_id] += float(r.amount)
        adjust[r.to_member_id] -= float(r.amount)
    return adjust


def _format_record(r: SettlementRecord, name_map: dict[int, str]) -> dict:
    return {
        "id": r.id,
        "from_member_id": r.from_member_id,
        "to_member_id": r.to_member_id,
        "from_nickname": name_map.get(r.from_member_id, ""),
        "to_nickname": name_map.get(r.to_member_id, ""),
        "amount": float(r.amount),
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
    if from_member_id == to_member_id:
        raise BadRequestError("付款人和收款人不能相同")
    name_map = await _member_name_map(db, book_id)
    if from_member_id not in name_map or to_member_id not in name_map:
        raise BadRequestError("成员不属于该账本")

    record = SettlementRecord(
        book_id=book_id,
        from_member_id=from_member_id,
        to_member_id=to_member_id,
        amount=round(amount, 2),
        created_by=created_by,
    )
    db.add(record)
    await db.flush()
    return _format_record(record, name_map)


async def delete_record(db: AsyncSession, book_id: int, record_id: int) -> None:
    """删除结算记录（撤销「已还款」）。必须按 book_id 过滤，防止跨账本访问。"""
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
