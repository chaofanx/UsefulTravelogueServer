"""导出业务逻辑 — 生成 Excel 文件。"""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.bill_service import get_bills
from app.services.settlement_service import get_team_settlement
from app.services.statistics_service import get_statistics


async def generate_excel(db: AsyncSession, book_id: int) -> BytesIO:
    """生成包含账单明细、分类汇总、分账方案的 Excel 文件。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。

    Returns:
        包含 Excel 二进制内容的 BytesIO 对象。
    """
    # 并行获取数据
    bills_data = await get_bills(db, book_id, size=10000)
    stats_data = await get_statistics(db, book_id)
    settlement_data = await get_team_settlement(db, book_id)

    wb = Workbook()

    # ---- Sheet 1: 账单明细 ----
    ws1 = wb.active
    ws1.title = "账单明细"

    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="4A90D9", end_color="4A90D9", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center")

    headers = ["日期", "类型", "金额(人民币)", "币种", "原币种金额", "汇率", "付款人", "参与分账人", "备注"]
    for col, h in enumerate(headers, 1):
        cell = ws1.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment

    row = 2
    for group in bills_data["groups"]:
        for bill in group["bills"]:
            if bill.get("exclude_from_split"):
                participants = "不计入分账"
            elif bill.get("split_participants"):
                participants = "、".join(bill["split_participants"])
            else:
                participants = "全员"
            ws1.cell(row=row, column=1, value=bill["date"])
            ws1.cell(row=row, column=2, value=bill["category"])
            ws1.cell(row=row, column=3, value=bill["amount"])
            ws1.cell(row=row, column=4, value=bill["currency"])
            ws1.cell(row=row, column=5, value=bill["original_amount"])
            ws1.cell(row=row, column=6, value=bill["exchange_rate"])
            ws1.cell(row=row, column=7, value=bill["payer"])
            ws1.cell(row=row, column=8, value=participants)
            ws1.cell(row=row, column=9, value=bill["remark"])
            row += 1

    # 设置列宽
    ws1.column_dimensions["A"].width = 14
    ws1.column_dimensions["B"].width = 10
    ws1.column_dimensions["C"].width = 14
    ws1.column_dimensions["D"].width = 8
    ws1.column_dimensions["E"].width = 14
    ws1.column_dimensions["F"].width = 12
    ws1.column_dimensions["G"].width = 12
    ws1.column_dimensions["H"].width = 24
    ws1.column_dimensions["I"].width = 30

    # ---- Sheet 2: 分类汇总 ----
    ws2 = wb.create_sheet("分类汇总")
    headers2 = ["分类", "金额", "占比(%)", "笔数"]
    for col, h in enumerate(headers2, 1):
        cell = ws2.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment

    row = 2
    for cat in stats_data["categories"]:
        ws2.cell(row=row, column=1, value=cat["name"])
        ws2.cell(row=row, column=2, value=cat["value"])
        ws2.cell(row=row, column=3, value=cat["percent"])
        ws2.cell(row=row, column=4, value=cat["count"])
        row += 1

    ws2.cell(row=row, column=1, value="合计").font = Font(bold=True)
    ws2.cell(row=row, column=2, value=stats_data["total_amount"]).font = Font(bold=True)

    ws2.column_dimensions["A"].width = 12
    ws2.column_dimensions["B"].width = 14
    ws2.column_dimensions["C"].width = 12
    ws2.column_dimensions["D"].width = 10

    # ---- Sheet 3: 分账方案 ----
    ws3 = wb.create_sheet("分账方案")
    headers3 = ["付款方", "收款方", "金额"]
    for col, h in enumerate(headers3, 1):
        cell = ws3.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment

    row = 2
    for t in settlement_data["transfers"]:
        ws3.cell(row=row, column=1, value=t["from"])
        ws3.cell(row=row, column=2, value=t["to"])
        ws3.cell(row=row, column=3, value=t["amount"])
        row += 1

    ws3.column_dimensions["A"].width = 14
    ws3.column_dimensions["B"].width = 14
    ws3.column_dimensions["C"].width = 14

    # 写入 BytesIO
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
