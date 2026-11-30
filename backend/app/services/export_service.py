import json
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..models import Receipt, ReceiptExtraction, Transaction
from .gemini_service import infer_section


SECTION_TITLES = [
    ("merchant_information", "Merchant Information"),
    ("transaction_information", "Transaction Information"),
    ("financial_summary", "Financial Summary"),
    ("additional_information", "Additional Information"),
    ("other_extracted_information", "Other Extracted Information"),
]
SUMMARY_SECTIONS = {"merchant_information", "transaction_information", "financial_summary"}
OTHER_SECTIONS = {"additional_information", "other_extracted_information"}


def excel_report(transactions: list[Transaction]) -> BytesIO:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Transactions"
    headers = ["Payer name", "Transaction ID", "Transaction date", "Amount", "Payment method", "Reference number"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    total = Decimal("0")
    for item in transactions:
        sheet.append([
            item.payer_name,
            item.transaction_id,
            item.transaction_date.isoformat(),
            float(item.amount),
            item.payment_method,
            item.reference_number,
        ])
        total += Decimal(item.amount)
    sheet.append([])
    sheet.append(["Total collection", "", "", float(total), "", ""])
    sheet.append(["Transaction count", len(transactions)])
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def pdf_report(transactions: list[Transaction], date_from: datetime | None = None, date_to: datetime | None = None) -> BytesIO:
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("Payment Collection Report", styles["Title"]),
        Paragraph(f"Report generation date: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}", styles["Normal"]),
        Spacer(1, 12),
    ]
    if date_from or date_to:
        story.append(Paragraph(f"Selected date range: {date_from or 'Start'} to {date_to or 'End'}", styles["Normal"]))
    total = sum((Decimal(item.amount) for item in transactions), Decimal("0"))
    payers = {" ".join(item.payer_name.casefold().split()) for item in transactions if item.payer_name}
    story.extend([
        Paragraph(f"Total amount collected: {total:.2f}", styles["Normal"]),
        Paragraph(f"Total number of transactions: {len(transactions)}", styles["Normal"]),
        Paragraph(f"Number of unique payers: {len(payers)}", styles["Normal"]),
        Spacer(1, 12),
    ])
    table_data = [["Payer", "Txn ID", "Date", "Amount", "Method", "Reference"]]
    for item in transactions:
        table_data.append([
            item.payer_name or "",
            item.transaction_id or "",
            item.transaction_date.strftime("%Y-%m-%d"),
            f"{Decimal(item.amount):.2f}",
            item.payment_method or "",
            item.reference_number or "",
        ])
    table = Table(table_data, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.grey),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
    ]))
    story.append(table)
    document.build(story)
    output.seek(0)
    return output


def _receipt_font(documents: list[tuple[Receipt, ReceiptExtraction | None]], include_raw_text: bool) -> str:
    def _doc_texts(receipt: Receipt, extraction: ReceiptExtraction | None):
        yield receipt.original_filename
        yield receipt.category_name or ""
        if extraction is None:
            return
        if include_raw_text:
            yield extraction.raw_text or ""
        for field in json.loads(extraction.fields_json):
            yield str(field.get("label", "")) + str(field.get("value") or "")
        for item in extraction.items:
            yield item.description or ""
            yield item.category or ""

    has_unicode = any(
        any(ord(character) > 127 for character in text)
        for receipt, extraction in documents
        for text in _doc_texts(receipt, extraction)
    )
    if not has_unicode:
        return "Helvetica"

    font_candidates = [
        os.getenv("PDF_UNICODE_FONT"),
        r"C:\Windows\Fonts\Nirmala.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in font_candidates:
        if not candidate or not Path(candidate).is_file():
            continue
        try:
            if "ReceiptUnicode" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("ReceiptUnicode", candidate, subfontIndex=0))
            return "ReceiptUnicode"
        except (OSError, ValueError):
            continue
    raise ValueError("A Unicode font is required to export non-English receipt text")


def receipt_documents_pdf(
    documents: list[tuple[Receipt, ReceiptExtraction]],
    include_raw_text: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
) -> BytesIO:
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
        title="Receipt extraction report",
    )
    font_name = _receipt_font(documents, include_raw_text)
    styles = getSampleStyleSheet()
    styles["Title"].fontName = font_name
    styles["Heading2"].fontName = font_name
    styles["Normal"].fontName = font_name
    body = ParagraphStyle(
        "ReceiptBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=12,
        alignment=TA_LEFT,
        wordWrap="CJK",
    )
    title = ParagraphStyle(
        "ReceiptTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=18,
        leading=22,
        spaceAfter=12,
    )
    confirmed_amounts = [_confirmed_receipt_amount(extraction) for _, extraction in documents]
    confirmed_total = sum(
        (amount for amount in confirmed_amounts if amount is not None),
        Decimal("0"),
    )
    categories = sorted({receipt.category_name or "Uncategorized" for receipt, _ in documents})
    period_labels = []
    if date_from is not None or date_to is not None:
        period_labels.append(f"{date_from or 'Start'} to {date_to or 'End'}")
    if month is not None or year is not None:
        period_labels.append(
            f"Calendar period: {year or 'Any year'}"
            + (f"-{month:02d}" if month is not None else "")
        )
    selected_period = " · ".join(period_labels) or "All dates"
    story = [
        Paragraph("Receipt extraction report", title),
        Paragraph(
            f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
            body,
        ),
        Paragraph(f"Selected date range: {escape(selected_period)}", body),
        Paragraph(f"Categories: {escape(', '.join(categories))}", body),
        Paragraph(
            f"Receipts: {len(documents)} · Confirmed spending: {confirmed_total:.2f} · "
            f"Incomplete amounts: {sum(amount is None for amount in confirmed_amounts)}",
            body,
        ),
        Spacer(1, 14),
    ]

    for document_index, (receipt, extraction) in enumerate(documents):
        if document_index:
            story.append(PageBreak())
        story.extend([
            Paragraph(escape(receipt.original_filename), styles["Heading2"]),
            Paragraph(
                f"Uploaded: {receipt.upload_date.strftime('%Y-%m-%d %H:%M')} · "
                f"Category: {escape(receipt.category_name or 'Uncategorized')} · "
                f"OCR engine: {escape(extraction.engine)} · Status: {escape(extraction.status)}",
                body,
            ),
            Spacer(1, 8),
        ])

        fields = _normalized_fields(extraction)
        for section_key, section_title in SECTION_TITLES:
            section_fields = [
                f for f in fields
                if f["section"] == section_key and f["value"] is not None and str(f["value"]).strip() != ""
            ]
            if not section_fields:
                continue
            story.append(Paragraph(section_title, styles["Heading2"]))
            field_rows = [[Paragraph("Field", body), Paragraph("Value", body)]]
            for field in section_fields:
                value_html = escape(str(field["value"])).replace("\n", "<br/>")
                field_rows.append([
                    Paragraph(escape(str(field["label"])), body),
                    Paragraph(value_html, body),
                ])
            field_table = Table(field_rows, colWidths=[165, 354], repeatRows=1, hAlign="LEFT")
            field_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2859e8")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.extend([field_table, Spacer(1, 10)])

        story.append(Paragraph("Product / Item Details", styles["Heading2"]))

        item_rows = [[
            Paragraph("Description", body),
            Paragraph("Category", body),
            Paragraph("Qty", body),
            Paragraph("Unit price", body),
            Paragraph("Total", body),
        ]]
        for item in sorted(extraction.items, key=lambda row: row.position):
            item_rows.append([
                Paragraph(escape(item.description), body),
                Paragraph(escape(item.category or ""), body),
                Paragraph(escape(item.quantity or ""), body),
                Paragraph(escape(item.unit_price or ""), body),
                Paragraph(escape(item.total or ""), body),
            ])
        if len(item_rows) == 1:
            item_rows.append([Paragraph("No line items extracted", body), "", "", "", ""])
        item_table = Table(
            item_rows,
            colWidths=[200, 105, 45, 80, 89],
            repeatRows=1,
            hAlign="LEFT",
        )
        item_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf0ff")),
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("SPAN", (0, 1), (4, 1)) if len(item_rows) == 2 and not extraction.items else ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([item_table, Spacer(1, 12)])

        if include_raw_text:
            story.append(Paragraph("Raw OCR text", styles["Heading2"]))
            raw_text = escape(extraction.raw_text).replace("\n", "<br/>")
            story.extend([Paragraph(raw_text or "No text captured.", body), Spacer(1, 10)])

    document.build(story)
    output.seek(0)
    return output


def _confirmed_receipt_amount(extraction: ReceiptExtraction) -> Decimal | None:
    fields = json.loads(extraction.fields_json)
    def amount_priority(field: dict) -> int:
        key = str(field.get("key") or "").casefold()
        label = " ".join(str(field.get("label") or "").casefold().split())
        if key in {"total_amount", "grand_total"} or label in {"grand total", "total amount"}:
            return 0
        if key == "amount" or label == "amount":
            return 1
        return 2

    candidates = sorted(
        (
            field for field in fields
            if amount_priority(field) < 2
            and field.get("confidence") in {"high", "manual"}
            and field.get("value")
        ),
        key=amount_priority,
    )
    for field in candidates:
        value = re.sub(r"[^\d,.-]", "", str(field["value"])).replace(",", "")
        try:
            amount = Decimal(value)
        except InvalidOperation:
            continue
        if amount > 0:
            return amount
    return None


def _normalized_fields(extraction: ReceiptExtraction) -> list[dict]:
    fields = json.loads(extraction.fields_json)
    normalized = []
    for field in fields:
        key = str(field.get("key") or "")
        label = str(field.get("label") or key)
        section = field.get("section") or infer_section(key, label)
        normalized.append({
            "key": key,
            "label": label,
            "section": section,
            "value": field.get("value"),
            "confidence": field.get("confidence", "review"),
        })
    return normalized


def _auto_size_sheet(sheet, min_width: int = 14, max_width: int = 52) -> None:
    for column_cells in sheet.columns:
        max_len = 0
        col_letter = get_column_letter(column_cells[0].column)
        for cell in column_cells:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            value = str(cell.value or "")
            longest_line = max((len(line) for line in value.splitlines()), default=0)
            if longest_line > max_len:
                max_len = longest_line
        sheet.column_dimensions[col_letter].width = max(min_width, min(max_width, max_len + 4))


def receipt_documents_excel(
    documents: list[tuple[Receipt, ReceiptExtraction]],
    include_raw_text: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
) -> BytesIO:
    workbook = Workbook()
    header_fill = PatternFill(start_color="2859E8", end_color="2859E8", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    summary_sheet = workbook.active
    summary_sheet.title = "Receipt Summary"
    summary_headers = ["Receipt ID", "Filename", "Category", "Uploaded", "OCR Engine", "Status", "Section", "Field", "Value", "Confidence"]
    summary_sheet.append(summary_headers)
    for cell in summary_sheet[1]:
        cell.font = header_font
        cell.fill = header_fill

    category_sheet = workbook.create_sheet(title="Category Summary")
    category_sheet.append([
        "Category",
        "Receipt Count",
        "Confirmed Amount Count",
        "Incomplete Amount Count",
        "Confirmed Spending",
        "Average",
        "Highest",
        "Lowest",
        "Report From",
        "Report To",
        "Month",
        "Year",
    ])
    for cell in category_sheet[1]:
        cell.font = header_font
        cell.fill = header_fill

    items_sheet = workbook.create_sheet(title="Item Details")
    items_headers = ["Receipt ID", "Filename", "Receipt Category", "Item #", "Description", "Item Category", "Quantity", "Unit Price", "Line Total", "Confidence"]
    items_sheet.append(items_headers)
    for cell in items_sheet[1]:
        cell.font = header_font
        cell.fill = header_fill

    other_sheet = workbook.create_sheet(title="Other Extracted Text")
    other_headers = ["Receipt ID", "Filename", "Category", "Section", "Field / Type", "Extracted Text / Notes"]
    other_sheet.append(other_headers)
    for cell in other_sheet[1]:
        cell.font = header_font
        cell.fill = header_fill

    section_labels = dict(SECTION_TITLES)

    for receipt, extraction in documents:
        fields = _normalized_fields(extraction)
        uploaded = receipt.upload_date.strftime("%Y-%m-%d %H:%M")
        category_name = receipt.category_name or "Uncategorized"

        summary_fields = [
            f for f in fields
            if f["section"] in SUMMARY_SECTIONS and (f["value"] is not None and str(f["value"]).strip() != "")
        ]
        if not summary_fields:
            summary_fields = [f for f in fields if f["section"] in SUMMARY_SECTIONS]

        for field in summary_fields:
            summary_sheet.append([
                receipt.id,
                receipt.original_filename,
                category_name,
                uploaded,
                extraction.engine,
                extraction.status,
                section_labels.get(field["section"], field["section"]),
                field["label"],
                field["value"] or "",
                field["confidence"],
            ])

        sorted_items = sorted(extraction.items, key=lambda row: row.position)
        for index, item in enumerate(sorted_items, start=1):
            items_sheet.append([
                receipt.id,
                receipt.original_filename,
                category_name,
                index,
                item.description,
                item.category or "",
                item.quantity or "",
                item.unit_price or "",
                item.total or "",
                item.confidence,
            ])

        other_fields = [
            f for f in fields
            if f["section"] in OTHER_SECTIONS and f["value"] is not None and str(f["value"]).strip() != ""
        ]
        for field in other_fields:
            other_sheet.append([
                receipt.id,
                receipt.original_filename,
                category_name,
                section_labels.get(field["section"], field["section"]),
                field["label"],
                str(field["value"]),
            ])

        if include_raw_text or not other_fields:
            if extraction.raw_text.strip():
                other_sheet.append([
                    receipt.id,
                    receipt.original_filename,
                    category_name,
                    "Raw OCR Text",
                    "Complete Raw Text",
                    extraction.raw_text,
                ])

    category_groups: dict[str, list[Decimal]] = {}
    for receipt, extraction in documents:
        category_name = receipt.category_name or "Uncategorized"
        category_groups.setdefault(category_name, [])
        amount = _confirmed_receipt_amount(extraction)
        if amount is not None:
            category_groups[category_name].append(amount)
    receipts_by_category: dict[str, int] = {}
    for receipt, _ in documents:
        category_name = receipt.category_name or "Uncategorized"
        receipts_by_category[category_name] = receipts_by_category.get(category_name, 0) + 1
    for category_name in sorted(receipts_by_category):
        amounts = category_groups[category_name]
        category_sheet.append([
            category_name,
            receipts_by_category[category_name],
            len(amounts),
            receipts_by_category[category_name] - len(amounts),
            float(sum(amounts, Decimal("0"))),
            float(sum(amounts, Decimal("0")) / len(amounts)) if amounts else "",
            float(max(amounts)) if amounts else "",
            float(min(amounts)) if amounts else "",
            date_from.isoformat() if date_from else "",
            date_to.isoformat() if date_to else "",
            month or "",
            year or "",
        ])

    for sheet in (summary_sheet, items_sheet, other_sheet, category_sheet):
        _auto_size_sheet(sheet)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def _parse_decimal_amount(raw_value: str | None) -> Decimal | None:
    if not raw_value:
        return None
    cleaned = re.sub(r"[^\d,.-]", "", str(raw_value)).replace(",", "")
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    return amount if amount >= 0 else None


def _consolidated_receipt_amount(extraction: ReceiptExtraction | None) -> tuple[Decimal | None, bool]:
    if extraction is None:
        return None, False
    confirmed = _confirmed_receipt_amount(extraction)
    if confirmed is not None:
        return confirmed, True
    fields = json.loads(extraction.fields_json)
    for target_key in ("total_amount", "grand_total", "amount"):
        for field in fields:
            key = str(field.get("key") or "").casefold()
            label = " ".join(str(field.get("label") or "").casefold().split())
            if key == target_key or label == target_key.replace("_", " "):
                parsed = _parse_decimal_amount(field.get("value"))
                if parsed is not None and parsed > 0:
                    return parsed, False
    item_total = Decimal("0")
    has_item_total = False
    for item in extraction.items:
        parsed = _parse_decimal_amount(item.total)
        if parsed is not None and parsed > 0:
            item_total += parsed
            has_item_total = True
    if has_item_total:
        return item_total, False
    return None, False


def _receipt_category_label(receipt: Receipt, extraction: ReceiptExtraction | None) -> str:
    if receipt.category_name:
        return receipt.category_name
    if extraction is not None:
        for field in json.loads(extraction.fields_json):
            if str(field.get("key") or "").casefold() == "category" and field.get("value"):
                return str(field["value"]).strip()
        item_categories = [item.category.strip() for item in extraction.items if item.category and item.category.strip()]
        if item_categories:
            return max(set(item_categories), key=item_categories.count)
    return "Uncategorized"


def _field_lookup(fields: list[dict], *keys: str) -> str:
    key_set = {k.casefold() for k in keys}
    for field in fields:
        if str(field.get("key") or "").casefold() in key_set and field.get("value"):
            return str(field["value"]).strip()
    return ""


def consolidated_receipt_pdf(
    documents: list[tuple[Receipt, ReceiptExtraction | None]],
    batch_title: str | None = None,
    include_raw_text: bool = False,
) -> BytesIO:
    output = BytesIO()
    report_title = (batch_title or "").strip() or "Consolidated Receipt Report"
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
        title=report_title,
    )
    font_name = _receipt_font(documents, include_raw_text)
    styles = getSampleStyleSheet()
    styles["Title"].fontName = font_name
    styles["Heading2"].fontName = font_name
    styles["Normal"].fontName = font_name
    body = ParagraphStyle(
        "ConsolidatedBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=12,
        alignment=TA_LEFT,
        wordWrap="CJK",
    )
    title_style = ParagraphStyle(
        "ConsolidatedTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=18,
        leading=22,
        spaceAfter=10,
    )
    heading_style = ParagraphStyle(
        "ConsolidatedHeading",
        parent=styles["Heading2"],
        fontName=font_name,
        fontSize=12,
        leading=15,
        spaceBefore=8,
        spaceAfter=6,
    )

    processed_count = 0
    failed_count = 0
    combined_total = Decimal("0")
    missing_amount_count = 0
    category_stats: dict[str, dict[str, Decimal | int]] = {}
    batch_rows = [[
        Paragraph("#", body),
        Paragraph("Receipt", body),
        Paragraph("Merchant", body),
        Paragraph("Category", body),
        Paragraph("Status", body),
        Paragraph("Total", body),
    ]]

    for idx, (receipt, extraction) in enumerate(documents, start=1):
        is_processed = receipt.processing_status == "processed" and extraction is not None
        if is_processed:
            processed_count += 1
        else:
            failed_count += 1
        amount, _is_confirmed = _consolidated_receipt_amount(extraction)
        if amount is not None:
            combined_total += amount
        else:
            missing_amount_count += 1

        category_label = _receipt_category_label(receipt, extraction)
        bucket = category_stats.setdefault(
            category_label,
            {"count": 0, "processed": 0, "total": Decimal("0")},
        )
        bucket["count"] = int(bucket["count"]) + 1
        if is_processed:
            bucket["processed"] = int(bucket["processed"]) + 1
        if amount is not None:
            bucket["total"] = Decimal(bucket["total"]) + amount

        fields = _normalized_fields(extraction) if extraction is not None else []
        merchant = _field_lookup(fields, "merchant_name", "payer_name") or "—"
        status_label = f"{receipt.processing_status}" + (f" ({extraction.engine})" if extraction else "")
        batch_rows.append([
            Paragraph(str(idx), body),
            Paragraph(escape(receipt.original_filename), body),
            Paragraph(escape(merchant), body),
            Paragraph(escape(category_label), body),
            Paragraph(escape(status_label), body),
            Paragraph(f"{amount:.2f}" if amount is not None else "—", body),
        ])

    story = [
        Paragraph(escape(report_title), title_style),
        Paragraph(f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}", body),
        Paragraph(
            f"Total receipts: {len(documents)} · Processed: {processed_count} · "
            f"Failed / incomplete: {failed_count}",
            body,
        ),
        Paragraph(
            f"Combined expenditure: {combined_total:.2f}"
            + (f" ({missing_amount_count} receipt(s) without parsed total)" if missing_amount_count else ""),
            body,
        ),
        Spacer(1, 12),
        Paragraph("Batch Processing Overview", heading_style),
    ]

    overview_table = Table(batch_rows, colWidths=[24, 155, 115, 85, 80, 60], repeatRows=1, hAlign="LEFT")
    overview_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2859e8")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([overview_table, Spacer(1, 14), Paragraph("Category-wise Expenditure Summary", heading_style)])

    category_rows = [[
        Paragraph("Category", body),
        Paragraph("Receipts", body),
        Paragraph("Processed", body),
        Paragraph("Expenditure", body),
        Paragraph("Share", body),
    ]]
    for category_name in sorted(category_stats, key=lambda name: (-Decimal(category_stats[name]["total"]), name.casefold())):
        stat = category_stats[category_name]
        cat_total = Decimal(stat["total"])
        share = (cat_total / combined_total * Decimal("100")) if combined_total > 0 else Decimal("0")
        category_rows.append([
            Paragraph(escape(category_name), body),
            Paragraph(str(stat["count"]), body),
            Paragraph(str(stat["processed"]), body),
            Paragraph(f"{cat_total:.2f}", body),
            Paragraph(f"{share:.1f}%", body),
        ])
    category_table = Table(category_rows, colWidths=[185, 70, 75, 110, 79], repeatRows=1, hAlign="LEFT")
    category_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3b73")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(category_table)

    for idx, (receipt, extraction) in enumerate(documents, start=1):
        story.append(PageBreak())
        category_label = _receipt_category_label(receipt, extraction)
        story.extend([
            Paragraph(f"Receipt {idx} of {len(documents)}: {escape(receipt.original_filename)}", heading_style),
            Paragraph(
                f"Uploaded: {receipt.upload_date.strftime('%Y-%m-%d %H:%M')} · "
                f"Category: {escape(category_label)} · "
                f"Status: {escape(receipt.processing_status)} · "
                f"OCR engine: {escape(extraction.engine if extraction else 'Not run')}",
                body,
            ),
            Spacer(1, 8),
        ])

        if extraction is None:
            story.append(
                Paragraph(
                    "No OCR extraction data was saved for this receipt (processing failed or has not been run yet).",
                    body,
                )
            )
            continue

        warnings = json.loads(extraction.warnings_json or "[]")
        if warnings:
            story.append(Paragraph("Processing Notes / Warnings", heading_style))
            for warning in warnings:
                story.append(Paragraph(f"• {escape(str(warning))}", body))
            story.append(Spacer(1, 6))

        fields = _normalized_fields(extraction)
        has_any_field = False
        for section_key, section_title in SECTION_TITLES:
            section_fields = [
                f for f in fields
                if f["section"] == section_key and f["value"] is not None and str(f["value"]).strip() != ""
            ]
            if not section_fields:
                continue
            has_any_field = True
            story.append(Paragraph(section_title, heading_style))
            field_rows = [[Paragraph("Field", body), Paragraph("Value", body)]]
            for field in section_fields:
                value_html = escape(str(field["value"])).replace("\n", "<br/>")
                field_rows.append([
                    Paragraph(escape(str(field["label"])), body),
                    Paragraph(value_html, body),
                ])
            field_table = Table(field_rows, colWidths=[165, 354], repeatRows=1, hAlign="LEFT")
            field_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2859e8")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.extend([field_table, Spacer(1, 8)])

        if not has_any_field:
            story.append(Paragraph("No structured fields were extracted for this receipt.", body))
            story.append(Spacer(1, 6))

        story.append(Paragraph("Product / Item Details", heading_style))
        item_rows = [[
            Paragraph("Description", body),
            Paragraph("Category", body),
            Paragraph("Qty", body),
            Paragraph("Unit price", body),
            Paragraph("Total", body),
        ]]
        for item in sorted(extraction.items, key=lambda row: row.position):
            item_rows.append([
                Paragraph(escape(item.description), body),
                Paragraph(escape(item.category or ""), body),
                Paragraph(escape(item.quantity or ""), body),
                Paragraph(escape(item.unit_price or ""), body),
                Paragraph(escape(item.total or ""), body),
            ])
        if len(item_rows) == 1:
            item_rows.append([Paragraph("No line items extracted", body), "", "", "", ""])
        item_table = Table(item_rows, colWidths=[200, 105, 45, 80, 89], repeatRows=1, hAlign="LEFT")
        item_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf0ff")),
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("SPAN", (0, 1), (4, 1)) if len(item_rows) == 2 and not extraction.items else ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ]))
        story.extend([item_table, Spacer(1, 10)])

        if include_raw_text:
            story.append(Paragraph("Raw OCR text", heading_style))
            raw_text = escape(extraction.raw_text or "").replace("\n", "<br/>")
            story.extend([Paragraph(raw_text or "No text captured.", body), Spacer(1, 8)])

    document.build(story)
    output.seek(0)
    return output
