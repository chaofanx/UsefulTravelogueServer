"""账单中的成员身份解析。

账单以成员 ID（book_members.id）标识付款人和分摊人。昵称字段（Bill.payer /
Bill.split_participants）作为展示快照和旧版客户端兼容保留：
- 写入：优先使用客户端传来的成员 ID；只传昵称时按「账本内唯一昵称」反查 ID。
- 读取：有 ID 用 ID；ID 缺失（历史数据、昵称重名无法回填）时回退到昵称。
"""

from app.core.exceptions import BadRequestError
from app.models.bill import Bill
from app.models.member import BookMember


def unique_name_map(members: list[BookMember]) -> dict[str, int]:
    """昵称 → 成员 ID。账本内昵称重名时该昵称有歧义，不放入映射。"""
    counts: dict[str, int] = {}
    for m in members:
        counts[m.nickname] = counts.get(m.nickname, 0) + 1
    return {m.nickname: m.id for m in members if counts[m.nickname] == 1}


def display_names(members: list[BookMember]) -> dict[int, str]:
    """成员 ID → 当前昵称。"""
    return {m.id: m.nickname for m in members}


def resolve_payer(
    members: list[BookMember], payer: str | None, payer_member_id: int | None
) -> tuple[str, int | None]:
    """返回 (付款人昵称, 付款人成员 ID)。传了成员 ID 时以 ID 为准。"""
    if payer_member_id is not None:
        by_id = {m.id: m for m in members}
        member = by_id.get(payer_member_id)
        if member is None:
            raise BadRequestError("付款人不属于该账本")
        return member.nickname, member.id
    return payer or "", unique_name_map(members).get(payer or "")


def resolve_split(
    members: list[BookMember],
    names: list[str] | None,
    member_ids: list[int] | None,
) -> tuple[list[str], list[int] | None]:
    """返回 (分摊人昵称列表, 分摊人成员 ID 列表)。

    只传昵称且有昵称无法唯一匹配成员时，ID 列表为 None，读取时回退到昵称。
    """
    if member_ids is not None:
        by_id = {m.id: m for m in members}
        if any(i not in by_id for i in member_ids):
            raise BadRequestError("分摊成员不属于该账本")
        ids = list(dict.fromkeys(member_ids))
        return [by_id[i].nickname for i in ids], ids
    names = list(names or [])
    name_map = unique_name_map(members)
    if all(n in name_map for n in names):
        return names, [name_map[n] for n in names]
    return names, None


def bill_payer_id(bill: Bill, name_map: dict[str, int]) -> int | None:
    """账单付款人的成员 ID；对应成员已被移除或昵称有歧义时为 None。"""
    if bill.payer_member_id is not None:
        return bill.payer_member_id
    return name_map.get(bill.payer)


def bill_participant_ids(
    bill: Bill, members: list[BookMember], name_map: dict[str, int]
) -> list[int]:
    """账单实际分摊人的成员 ID 列表；未指定分摊人时为活跃成员（无活跃则回退全员）。"""
    all_member_ids = {m.id for m in members}
    if bill.split_member_ids:
        return [i for i in bill.split_member_ids if i in all_member_ids]
    if bill.split_participants:
        return [name_map[n] for n in bill.split_participants if n in name_map]
    active_ids = [m.id for m in members if m.is_active]
    return active_ids if active_ids else [m.id for m in members]
