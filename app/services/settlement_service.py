"""分账业务逻辑。

智能简化分账算法：
1. 计算每个成员的净余额（已付 - 应付）
2. 将成员分为债权方（净余额 > 0）和债务方（净余额 < 0）
3. 贪心匹配，减少转账链路
"""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import Bill
from app.models.member import BookMember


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


def _get_participants_for_bill(bill: Bill, member_nicknames: list[str]) -> list[str]:
    """返回该账单的实际分账参与人列表。

    如果账单有明确的 split_participants，使用它们（与现有成员取交集）；
    否则回退为全员参与（向后兼容）。
    """
    if bill.split_participants and len(bill.split_participants) > 0:
        # ORM JSON() 自动反序列化，bill.split_participants 已是 Python list
        return [n for n in bill.split_participants if n in member_nicknames]
    return member_nicknames


async def _smart_settlement(db: AsyncSession, book_id: int) -> dict:
    """智能简化分账：自动合并循环债务，最小化转账链路。

    算法：
    1. 按每笔账单的参与人计算每人已付和应付
    2. 计算每个成员的净余额（已付 - 应付）
    3. 收款方（net > 0）和付款方（net < 0）分别排序
    4. 贪心匹配大额转账
    """
    bills, members = await _load_bills_and_members(db, book_id)
    member_count = len(members)
    if member_count == 0:
        return {"mode": "smart", "description": "", "settlements": []}

    # 构建成员信息映射
    member_map = {}
    for m in members:
        member_map[m.nickname] = {
            "id": m.user_id or m.id,
            "nickname": m.nickname,
            "avatar": m.avatar or "",
            "avatar_color": m.avatar_color or "",
        }

    member_nicknames = list(member_map.keys())

    # 按每笔账单的参与人计算已付和应付
    paid_map: dict[str, float] = defaultdict(float)
    owe_map: dict[str, float] = defaultdict(float)
    total_amount = 0.0

    for b in bills:
        paid_map[b.payer] += float(b.amount)
        total_amount += float(b.amount)
        participants = _get_participants_for_bill(b, member_nicknames)
        if participants:
            share = float(b.amount) / len(participants)
            for p in participants:
                owe_map[p] += share

    # 计算净余额（正数=应收，负数=应付）
    net_balances = []
    for m in members:
        paid = paid_map.get(m.nickname, 0.0)
        owed = owe_map.get(m.nickname, 0.0)
        net = paid - owed
        if abs(net) > 0.01:  # 忽略极小金额
            net_balances.append({
                "member": member_map[m.nickname],
                "net": round(net, 2),
            })

    # 分离应收方和应付方
    creditors = sorted(
        [n for n in net_balances if n["net"] > 0],
        key=lambda x: -x["net"],  # 应收最多排前面
    )
    debtors = sorted(
        [n for n in net_balances if n["net"] < 0],
        key=lambda x: x["net"],  # 应付最多（负最多）排前面
    )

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
    member_count = len(members)
    if member_count == 0:
        return {"mode": "traditional", "description": "", "settlements": []}

    # 构建成员信息
    member_map = {}
    for m in members:
        member_map[m.nickname] = {
            "id": m.user_id or m.id,
            "nickname": m.nickname,
            "avatar": m.avatar or "",
            "avatar_color": m.avatar_color or "",
        }

    member_nicknames = list(member_map.keys())

    # 对每笔账单，按参与人分摊，非付款人需向付款人转账
    transfer_map: dict[tuple[str, str], float] = defaultdict(float)  # (from, to) -> amount

    for bill in bills:
        participants = _get_participants_for_bill(bill, member_nicknames)
        if not participants:
            continue
        share_per_person = float(bill.amount) / len(participants)
        payer = bill.payer
        for name in participants:
            if name != payer:
                key = (name, payer)
                transfer_map[key] += share_per_person

    # 合并相同方向的转账
    settlements = []
    for (from_name, to_name), amount in transfer_map.items():
        if amount > 0.01:
            settlements.append({
                "from_user": member_map.get(from_name, {"id": 0, "nickname": from_name, "avatar": "", "avatar_color": ""}),
                "to_user": member_map.get(to_name, {"id": 0, "nickname": to_name, "avatar": "", "avatar_color": ""}),
                "amount": round(amount, 2),
                "description": f"需转账给{to_name}",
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
