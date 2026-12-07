import json
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..models import Receipt, ReceiptExtraction, Transaction
from .document_service import append_source_pdf, combine_valid_documents_to_pdf
from .gemini_service import infer_section
from .weasyprint_pdf import render_html_to_pdf


SECTION_TITLES = [
    ("merchant_information", "Merchant Information"),
    ("transaction_information", "Transaction Information"),
    ("financial_summary", "Financial Summary"),
    ("additional_information", "Additional Information"),
    ("other_extracted_information", "Other Extracted Information"),
]
SUMMARY_SECTIONS = {"merchant_information", "transaction_information", "financial_summary"}
OTHER_SECTIONS = {"additional_information", "other_extracted_information"}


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


def _confirmed_receipt_amount(extraction: ReceiptExtraction, fields: list[dict] | None = None) -> Decimal | None:
    if fields is None:
        fields = json.loads(extraction.fields_json)
    def amount_priority(field: dict) -> int:
        key = str(field.get("key") or "").casefold()
        label = " ".join(str(field.get("label") or "").casefold().split())
        if key in {"total_amount", "grand_total", "amount_in_digits"} or label in {"grand total", "total amount", "amount in digits"}:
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
        text = re.sub(r"/-\s*$", "", str(field["value"]).strip())
        value = re.sub(r"[^\d,.-]", "", text).replace(",", "").lstrip(".").rstrip(".-")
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
    documents: list[tuple[Receipt, ReceiptExtraction | None]],
    include_raw_text: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    month: int | None = None,
    year: int | None = None,
) -> BytesIO:
    workbook = Workbook()
    header_fill = PatternFill(start_color="8C7350", end_color="8C7350", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    section_fill = PatternFill(start_color="E6E2D0", end_color="E6E2D0", fill_type="solid")
    section_font = Font(bold=True, size=12, color="3B2F20")
    total_fill = PatternFill(start_color="F3EDE2", end_color="F3EDE2", fill_type="solid")
    grand_fill = PatternFill(start_color="C0A24A", end_color="C0A24A", fill_type="solid")
    bold_font = Font(bold=True, color="3B2F20")
    label_font = Font(bold=True, color="6E5A3E")
    thin_side = Side(style="thin", color="D5CEB8")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    currency_fmt = "₹#,##0.00"

    report_sheet = workbook.active
    report_sheet.title = "Consolidated Report"
    report_sheet.append(["Consolidated Receipt Report"])
    report_sheet["A1"].font = Font(bold=True, size=14, color="3B2F20")
    subtitle_parts = [
        f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
        f"Selected receipts: {len(documents)}",
    ]
    if date_from or date_to:
        subtitle_parts.append(
            f"Range: {date_from.strftime('%d-%m-%Y') if date_from else '...'} to {date_to.strftime('%d-%m-%Y') if date_to else '...'}"
        )
    report_sheet.append([" · ".join(subtitle_parts)])
    report_sheet["A2"].font = Font(size=10, color="6E5A3E")
    report_sheet.append([])
    report_sheet.freeze_panes = "A4"

    # Group receipts by (kind, category_label) and stable entity_group_id (or normalized entity fallback)
    category_groups: dict[tuple[str, str], dict[str, dict]] = {}
    for receipt, extraction in documents:
        fields = _normalized_fields(extraction) if extraction is not None else []
        category_label = receipt.category_name or _receipt_category_label(receipt, extraction) or "Uncategorized"
        kind = _category_kind(category_label, fields)

        entity_group = getattr(receipt, "entity_group", None)
        if entity_group is not None and not entity_group.is_missing:
            entity_name = entity_group.name
            entity_address = entity_group.address or ""
            stable_key = f"id:{entity_group.id}"
        else:
            if kind == "temple":
                entity_name = (
                    _field_lookup(fields, "temple_name", "organization_name", "merchant_name")
                    or (extraction.extracted_merchant if extraction and extraction.extracted_merchant else None)
                    or "Unknown Temple"
                )
                entity_address = _field_lookup(fields, "temple_address", "merchant_address", "address")
            else:
                entity_name = (
                    _field_lookup(fields, "merchant_name", "vendor_name", "organization_name", "temple_name")
                    or (extraction.extracted_merchant if extraction and extraction.extracted_merchant else None)
                    or "Unknown Merchant"
                )
                entity_address = _field_lookup(fields, "merchant_address", "temple_address", "address")
            stable_key = None

        cat_key = (kind, category_label)
        entities = category_groups.setdefault(cat_key, {})
        norm_name = _normalize_entity_text(entity_name)
        norm_addr = _normalize_entity_text(entity_address)
        pin = _extract_pin_code(entity_address) or _extract_pin_code(entity_name)

        if stable_key is not None:
            matched_key = stable_key if stable_key in entities else None
        else:
            matched_key = _find_matching_entity_group(entities, entity_name, entity_address)

        if matched_key is None:
            matched_key = stable_key or f"{norm_name}::{norm_addr}"
            entities[matched_key] = {
                "name": entity_name,
                "norm_name": norm_name,
                "address": entity_address,
                "norm_address": norm_addr,
                "pin": pin,
                "category_label": category_label,
                "kind": kind,
                "documents": [],
            }
        entities[matched_key]["documents"].append((receipt, extraction, fields))

    grand_total = Decimal("0.00")
    total_groups = 0
    first_filter_range: str | None = None

    for (kind, category_label), entities in category_groups.items():
        for group in entities.values():
            total_groups += 1
            docs = group["documents"]

            def _doc_sort_key(doc_tuple):
                rcpt, ext_row, norm_fields = doc_tuple
                amt, _ = _consolidated_receipt_amount(ext_row, fields=norm_fields)
                return (amt is None, -(amt or Decimal("0")), rcpt.id)

            sorted_docs = sorted(docs, key=_doc_sort_key)

            # Section heading
            report_sheet.append([group["name"].upper()])
            sec_row = report_sheet.max_row
            for col_idx in range(1, 7):
                c = report_sheet.cell(row=sec_row, column=col_idx)
                c.fill = section_fill
                c.font = section_font

            # Entity metadata displayed ONCE per group
            name_label = "Temple Name:" if kind == "temple" else "Merchant / Entity:"
            report_sheet.append([name_label, group["name"]])
            report_sheet.cell(row=report_sheet.max_row, column=1).font = label_font
            report_sheet.cell(row=report_sheet.max_row, column=2).font = bold_font

            report_sheet.append(["Address:", group["address"] or "—"])
            report_sheet.cell(row=report_sheet.max_row, column=1).font = label_font

            report_sheet.append(["Category:", category_label])
            report_sheet.cell(row=report_sheet.max_row, column=1).font = label_font

            if kind == "temple":
                headers = ["Sl. No.", "Receipt Number", "Date", "Donor Name", "Amount"]
                amount_col = 5
            elif kind == "vegetable":
                headers = ["Sl. No.", "Receipt Number", "Date", "Item / Product", "Quantity", "Unit Price", "Amount"]
                amount_col = 7
            else:
                headers = ["Sl. No.", "Receipt Number", "Date", "Payer / Description", "Payment Method", "Amount"]
                amount_col = 6

            report_sheet.append(headers)
            hdr_row = report_sheet.max_row
            for col_idx in range(1, len(headers) + 1):
                c = report_sheet.cell(row=hdr_row, column=col_idx)
                c.font = header_font
                c.fill = header_fill
                c.border = cell_border
                c.alignment = Alignment(
                    horizontal="right" if col_idx == amount_col else ("center" if col_idx == 1 else "left"),
                    vertical="center",
                )

            group_total = Decimal("0.00")
            for idx, (receipt, ext_row, fields) in enumerate(sorted_docs, start=1):
                amt, _ = _consolidated_receipt_amount(ext_row, fields=fields)
                if amt is not None:
                    group_total += amt
                receipt_no = (
                    _field_lookup(fields, "receipt_number", "invoice_number", "bill_number")
                    or (ext_row.extracted_receipt_number if ext_row and ext_row.extracted_receipt_number else "")
                )
                date_str, _ = _receipt_date_display(fields, ext_row)
                if date_str == "—":
                    date_str = ""

                if kind == "temple":
                    donor = (
                        _field_lookup(fields, "donor_name", "payer_name", "customer_name")
                        or (ext_row.extracted_donor if ext_row and ext_row.extracted_donor else "")
                    )
                    row_values = [
                        idx,
                        receipt_no,
                        date_str,
                        donor,
                        float(amt) if amt is not None else "",
                    ]
                elif kind == "vegetable":
                    item_desc = ""
                    qty_val = ""
                    unit_val = ""
                    if ext_row is not None and ext_row.items:
                        sorted_items = sorted(ext_row.items, key=lambda it: it.position)
                        item_desc = ", ".join(it.description for it in sorted_items if it.description)
                        if len(sorted_items) == 1:
                            qty_val = sorted_items[0].quantity or ""
                            unit_val = sorted_items[0].unit_price or ""
                    if not item_desc:
                        item_desc = _field_lookup(fields, "item_name", "product_name", "description") or receipt.original_filename
                    row_values = [
                        idx,
                        receipt_no,
                        date_str,
                        item_desc,
                        qty_val,
                        unit_val,
                        float(amt) if amt is not None else "",
                    ]
                else:
                    payer = (
                        _field_lookup(fields, "payer_name", "donor_name", "customer_name", "description")
                        or (ext_row.extracted_donor if ext_row and ext_row.extracted_donor else "")
                        or receipt.original_filename
                    )
                    pay_method = (
                        _field_lookup(fields, "payment_method")
                        or (ext_row.extracted_payment_method if ext_row and ext_row.extracted_payment_method else "")
                    )
                    row_values = [
                        idx,
                        receipt_no,
                        date_str,
                        payer,
                        pay_method,
                        float(amt) if amt is not None else "",
                    ]

                report_sheet.append(row_values)
                cur_row = report_sheet.max_row
                for col_idx in range(1, len(headers) + 1):
                    c = report_sheet.cell(row=cur_row, column=col_idx)
                    c.border = cell_border
                    if col_idx == 1:
                        c.alignment = Alignment(horizontal="center", vertical="center")
                    elif col_idx == amount_col:
                        c.alignment = Alignment(horizontal="right", vertical="center")
                        if amt is not None:
                            c.number_format = currency_fmt
                    else:
                        c.alignment = Alignment(horizontal="left", vertical="center")

            if first_filter_range is None and sorted_docs:
                last_col_letter = get_column_letter(len(headers))
                first_filter_range = f"A{hdr_row}:{last_col_letter}{report_sheet.max_row}"

            grand_total += group_total
            total_row_vals = [""] * len(headers)
            total_row_vals[0] = "Total"
            total_row_vals[3] = f"{len(sorted_docs)} receipt(s)"
            total_row_vals[amount_col - 1] = float(group_total)
            report_sheet.append(total_row_vals)
            tot_row = report_sheet.max_row
            for col_idx in range(1, len(headers) + 1):
                c = report_sheet.cell(row=tot_row, column=col_idx)
                c.font = bold_font
                c.fill = total_fill
                c.border = cell_border
                if col_idx == amount_col:
                    c.alignment = Alignment(horizontal="right", vertical="center")
                    c.number_format = currency_fmt

            report_sheet.append([])

    if documents:
        grand_row_vals = ["GRAND TOTAL", "", "", f"{len(documents)} receipt(s) across {total_groups} group(s)", float(grand_total)]
        report_sheet.append(grand_row_vals)
        g_row = report_sheet.max_row
        for col_idx in range(1, 6):
            c = report_sheet.cell(row=g_row, column=col_idx)
            c.font = Font(bold=True, color="3B2F20")
            c.fill = grand_fill
            c.border = cell_border
            if col_idx == 5:
                c.alignment = Alignment(horizontal="right", vertical="center")
                c.number_format = currency_fmt

    if first_filter_range is not None:
        report_sheet.auto_filter.ref = first_filter_range

    summary_sheet = workbook.create_sheet(title="Receipt Summary")
    summary_headers = ["Receipt ID", "Filename", "Category", "Entity", "Uploaded", "OCR Engine", "Status", "Section", "Field", "Value", "Confidence"]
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
        uploaded = receipt.upload_date.strftime("%Y-%m-%d %H:%M")
        category_name = receipt.category_name or "Uncategorized"
        entity_label = receipt.entity_name or ""

        if extraction is None:
            summary_sheet.append([
                receipt.id,
                receipt.original_filename,
                category_name,
                entity_label,
                uploaded,
                "",
                receipt.processing_status,
                "Status",
                "OCR Status",
                _ocr_status_placeholder(receipt),
                "not_found",
            ])
            continue

        fields = [f for f in _normalized_fields(extraction) if f["key"] != "amount_in_words"]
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
                entity_label,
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

    category_amount_groups: dict[str, list[Decimal]] = {}
    for receipt, extraction in documents:
        category_name = receipt.category_name or "Uncategorized"
        category_amount_groups.setdefault(category_name, [])
        if extraction is not None:
            amount, _ = _consolidated_receipt_amount(extraction)
            if amount is not None:
                category_amount_groups[category_name].append(amount)
    receipts_by_category: dict[str, int] = {}
    for receipt, _ in documents:
        category_name = receipt.category_name or "Uncategorized"
        receipts_by_category[category_name] = receipts_by_category.get(category_name, 0) + 1
    for category_name in sorted(receipts_by_category):
        amounts = category_amount_groups[category_name]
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

    for sheet in (report_sheet, summary_sheet, items_sheet, other_sheet, category_sheet):
        _auto_size_sheet(sheet)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


def _parse_decimal_amount(raw_value: str | None) -> Decimal | None:
    if not raw_value:
        return None
    text = re.sub(r"/-\s*$", "", str(raw_value).strip())
    cleaned = re.sub(r"[^\d,.-]", "", text).replace(",", "").lstrip(".").rstrip(".-")
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    return amount if amount >= 0 else None


def _consolidated_receipt_amount(
    extraction: ReceiptExtraction | None,
    fields: list[dict] | None = None,
) -> tuple[Decimal | None, bool]:
    if extraction is None:
        return None, False
    if fields is None:
        fields = json.loads(extraction.fields_json)
    confirmed = _confirmed_receipt_amount(extraction, fields=fields)
    if confirmed is not None:
        return confirmed, True
    for target_key in ("amount_in_digits", "total_amount", "grand_total", "amount"):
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
    batch_id: str | None = None,
    source_pdf_path: Path | None = None,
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

        category_label = _receipt_category_label(receipt, extraction)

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
    ]
    if batch_id:
        story.append(Paragraph(f"Batch ID: {escape(batch_id)}", body))
    story.extend([
        Spacer(1, 12),
        Paragraph("Batch Processing Overview", heading_style),
    ])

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
    story.extend([overview_table, Spacer(1, 14)])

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


def grouped_temple_pdf(
    documents: list[tuple[Receipt, ReceiptExtraction]],
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> BytesIO:
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
        title="Consolidated Temple Donation Report",
    )
    font_name = _receipt_font(documents, include_raw_text=False)
    currency_prefix = "₹" if font_name != "Helvetica" else "Rs. "
    styles = getSampleStyleSheet()
    styles["Title"].fontName = font_name
    styles["Heading2"].fontName = font_name
    styles["Normal"].fontName = font_name

    body = ParagraphStyle(
        "TempleBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=12,
        alignment=TA_LEFT,
        wordWrap="CJK",
    )
    temple_title = ParagraphStyle(
        "TempleTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=16,
        leading=20,
        spaceAfter=4,
        alignment=TA_LEFT,
    )
    summary_style = ParagraphStyle(
        "TempleSummary",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10,
        leading=14,
        spaceBefore=6,
    )

    groups: dict[str, dict] = {}
    for receipt, extraction in documents:
        fields = _normalized_fields(extraction)
        temple_name = (
            _field_lookup(fields, "temple_name", "organization_name", "merchant_name")
            or (extraction.extracted_merchant if extraction.extracted_merchant else None)
            or "Unknown Temple"
        )
        temple_address = _field_lookup(fields, "temple_address", "merchant_address", "address")
        norm_name = _normalize_entity_text(temple_name)
        norm_addr = _normalize_entity_text(temple_address)
        pin = _extract_pin_code(temple_address) or _extract_pin_code(temple_name)

        matched_key = _find_matching_entity_group(groups, temple_name, temple_address)
        if matched_key is None:
            matched_key = f"{norm_name}::{norm_addr}"
            groups[matched_key] = {
                "name": temple_name,
                "norm_name": norm_name,
                "address": temple_address,
                "norm_address": norm_addr,
                "pin": pin,
                "records": [],
            }

        receipt_no = (
            _field_lookup(fields, "receipt_number", "invoice_number", "receipt_code", "transaction_id")
            or extraction.extracted_receipt_number
            or "—"
        )
        date_str, parsed_date = _receipt_date_display(fields, extraction)
        donor_name = (
            _field_lookup(fields, "donor_name", "payer_name", "customer_name")
            or extraction.extracted_donor
            or "—"
        )
        amount_words = _field_lookup(fields, "amount_in_words") or "—"
        amount_val = extraction.extracted_amount
        if amount_val is None:
            amount_val, _ = _consolidated_receipt_amount(extraction)
        payment_method = (
            _field_lookup(fields, "payment_method")
            or extraction.extracted_payment_method
            or ""
        )

        groups[matched_key]["records"].append({
            "receipt_no": receipt_no,
            "date_str": date_str or "—",
            "parsed_date": parsed_date,
            "donor_name": donor_name,
            "amount_words": amount_words,
            "amount": Decimal(amount_val) if amount_val is not None else None,
            "payment_method": payment_method,
        })

    story = []
    for group_idx, group in enumerate(groups.values()):
        if group_idx > 0:
            story.append(PageBreak())

        records = sorted(
            group["records"],
            key=lambda rec: (
                rec["amount"] is None,
                -(rec["amount"] if rec["amount"] is not None else Decimal("0")),
            ),
        )
        dates = [r["parsed_date"] for r in records if r["parsed_date"] is not None]
        if date_from and date_to:
            date_range_text = f"{date_from.strftime('%d/%m/%Y')} – {date_to.strftime('%d/%m/%Y')}"
        elif dates:
            min_dt = min(dates).strftime("%d/%m/%Y")
            max_dt = max(dates).strftime("%d/%m/%Y")
            date_range_text = min_dt if min_dt == max_dt else f"{min_dt} – {max_dt}"
        else:
            date_range_text = "All dates"

        story.append(Paragraph(escape(group["name"].upper()), temple_title))
        if group["address"]:
            story.append(Paragraph(f"Address: {escape(group['address'])}", body))
        story.append(Paragraph(f"Date Range: {escape(date_range_text)}", body))
        story.append(Spacer(1, 10))

        table_rows = [[
            Paragraph("Sl. No.", body),
            Paragraph("Receipt No.", body),
            Paragraph("Date", body),
            Paragraph("Donor Name", body),
            Paragraph("Amount", body),
        ]]

        total_collected = Decimal("0.00")
        payment_totals: dict[str, tuple[int, Decimal]] = {}
        for idx, rec in enumerate(records, start=1):
            amt = rec["amount"]
            if amt is not None:
                total_collected += amt
                amt_text = f"{currency_prefix}{amt:,.2f}"
            else:
                amt_text = "—"
            pm = rec["payment_method"].strip() if rec["payment_method"] else ""
            if pm:
                cnt, pm_sum = payment_totals.get(pm, (0, Decimal("0.00")))
                payment_totals[pm] = (cnt + 1, pm_sum + (amt or Decimal("0.00")))

            table_rows.append([
                Paragraph(str(idx), body),
                Paragraph(escape(str(rec["receipt_no"])), body),
                Paragraph(escape(str(rec["date_str"])), body),
                Paragraph(escape(str(rec["donor_name"])), body),
                Paragraph(escape(amt_text), body),
            ])

        donation_table = Table(
            table_rows,
            colWidths=[42, 82, 78, 222, 95],
            repeatRows=1,
            hAlign="LEFT",
        )
        donation_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2859e8")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8deea")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.extend([donation_table, Spacer(1, 10)])

        story.append(Paragraph(f"Total number of donations: {len(records)}", summary_style))
        story.append(Paragraph(f"Total amount collected: {currency_prefix}{total_collected:,.2f}", summary_style))
        if payment_totals:
            pm_summary = ", ".join(
                f"{escape(method)}: {cnt} ({currency_prefix}{pm_sum:,.2f})"
                for method, (cnt, pm_sum) in sorted(payment_totals.items())
            )
            story.append(Paragraph(f"Payment methods: {pm_summary}", body))

    document.build(story)
    output.seek(0)
    return output


def _draw_page_number(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#68758a"))
    canvas.drawRightString(A4[0] - 36, 20, f"Page {doc.page}")
    canvas.restoreState()


def _extract_pin_code(text: str) -> str | None:
    match = re.search(r"\b(\d{6})\b", text or "")
    return match.group(1) if match else None


def _normalize_entity_text(text: str) -> str:
    cleaned = re.sub(r"[?.,;:!\"'()\[\]{}/\\\-–—]+", " ", (text or "").casefold())
    return " ".join(cleaned.split())


def _clean_score(text: str) -> tuple[int, int]:
    """Higher score = fewer '?' artifacts and more characters."""
    return (-text.count("?"), len(text.strip()))


def _find_matching_entity_group(
    entities: dict[str, dict],
    entity_name: str,
    entity_address: str,
) -> str | None:
    norm_name = _normalize_entity_text(entity_name)
    norm_addr = _normalize_entity_text(entity_address)
    pin = _extract_pin_code(entity_address) or _extract_pin_code(entity_name)

    for existing_key, existing_group in entities.items():
        existing_name = existing_group["norm_name"]
        existing_addr = existing_group["norm_address"]
        existing_pin = existing_group.get("pin")

        # Safeguard: different 6-digit PIN codes always denote different locations.
        if pin and existing_pin and pin != existing_pin:
            continue

        name_sim = SequenceMatcher(None, norm_name, existing_name).ratio()
        addr_sim = (
            SequenceMatcher(None, norm_addr, existing_addr).ratio()
            if norm_addr and existing_addr
            else 0.0
        )

        same_name = norm_name == existing_name
        compatible_addr = (
            not norm_addr
            or not existing_addr
            or norm_addr == existing_addr
            or addr_sim >= 0.72
        )
        same_pin_and_addr = bool(pin and existing_pin and pin == existing_pin and addr_sim >= 0.68)

        if (same_name and compatible_addr) or (
            name_sim >= 0.65 and (same_pin_and_addr or addr_sim >= 0.72)
        ):
            if _clean_score(entity_name) > _clean_score(existing_group["name"]):
                existing_group["name"] = entity_name
                existing_group["norm_name"] = norm_name
            if entity_address and (
                not existing_group["address"]
                or _clean_score(entity_address) > _clean_score(existing_group["address"])
            ):
                existing_group["address"] = entity_address
                existing_group["norm_address"] = norm_addr
            if pin and not existing_pin:
                existing_group["pin"] = pin
            return existing_key

    return None


def _receipt_date_display(fields: list[dict], ext: ReceiptExtraction | None) -> tuple[str, datetime | None]:
    date_str = _field_lookup(fields, "receipt_date", "date", "transaction_date")
    parsed_date = ext.extracted_date if ext and ext.extracted_date else None
    if not date_str and parsed_date:
        date_str = parsed_date.strftime("%d/%m/%Y")
    return date_str or "—", parsed_date


def _category_kind(category_name: str, fields: list[dict]) -> str:
    lowered = category_name.casefold()
    if "temple" in lowered or _field_lookup(fields, "temple_name"):
        return "temple"
    if "vegetable" in lowered or "veggie" in lowered:
        return "vegetable"
    return "general"


def _ocr_status_placeholder(receipt: Receipt) -> str:
    if receipt.processing_status == "failed":
        return "OCR failed"
    if receipt.processing_status == "processed":
        return "OCR unavailable"
    return "Pending OCR"


def consolidated_category_report_pdf(
    documents: list[tuple[Receipt, ReceiptExtraction | None]],
    file_items: list[tuple[str, Path]] | None = None,
    include_raw_text: bool = False,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    append_originals: bool = False,
    report_title: str | None = None,
    batch_id: str | None = None,
) -> tuple[BytesIO, list[str]]:
    """Build one consolidated A4 PDF grouped by category and entity using WeasyPrint + Jinja2."""
    del file_items, append_originals
    warnings: list[str] = []

    category_groups: dict[tuple[str, str], dict[str, dict]] = {}
    unscanned_files: list[str] = []
    failed_files: list[str] = []
    unavailable_files: list[str] = []

    for receipt, extraction in documents:
        fields = _normalized_fields(extraction) if extraction is not None else []
        category_label = receipt.category_name or _receipt_category_label(receipt, extraction) or "Uncategorized"
        kind = _category_kind(category_label, fields)
        if extraction is None:
            if receipt.processing_status == "failed":
                failed_files.append(receipt.original_filename)
            elif receipt.processing_status == "processed":
                unavailable_files.append(receipt.original_filename)
            else:
                unscanned_files.append(receipt.original_filename)

        if kind == "temple":
            entity_name = (
                _field_lookup(fields, "temple_name", "organization_name", "merchant_name")
                or (extraction.extracted_merchant if extraction and extraction.extracted_merchant else None)
                or "Unknown Temple"
            )
            entity_address = _field_lookup(fields, "temple_address", "merchant_address", "address")
        else:
            entity_name = (
                _field_lookup(fields, "merchant_name", "organization_name", "temple_name")
                or (extraction.extracted_merchant if extraction and extraction.extracted_merchant else None)
                or "Unknown Merchant"
            )
            entity_address = _field_lookup(fields, "merchant_address", "temple_address", "address")

        cat_key = (kind, category_label)
        entities = category_groups.setdefault(cat_key, {})
        norm_name = _normalize_entity_text(entity_name)
        norm_addr = _normalize_entity_text(entity_address)
        pin = _extract_pin_code(entity_address) or _extract_pin_code(entity_name)

        matched_key = _find_matching_entity_group(entities, entity_name, entity_address)
        if matched_key is None:
            matched_key = f"{norm_name}::{norm_addr}"
            entities[matched_key] = {
                "name": entity_name,
                "norm_name": norm_name,
                "address": entity_address,
                "norm_address": norm_addr,
                "pin": pin,
                "category_label": category_label,
                "kind": kind,
                "documents": [],
            }

        entities[matched_key]["documents"].append((receipt, extraction, fields))

    if failed_files:
        warnings.append(
            f"OCR failed for: {', '.join(failed_files)} (included with unavailable fields)."
        )
    if unscanned_files:
        warnings.append(
            f"OCR not yet run for: {', '.join(unscanned_files)} (included with pending status)."
        )
    if unavailable_files:
        warnings.append(
            f"OCR data is unavailable for: {', '.join(unavailable_files)} (included with missing fields)."
        )

    rendered_groups: list[dict] = []
    overall_total = Decimal("0.00")

    for (kind, category_label), entities in category_groups.items():
        for group in entities.values():
            docs = group["documents"]
            dates = [
                ext.extracted_date
                for _receipt, ext, _ in docs
                if ext and ext.extracted_date
            ]
            if date_from and date_to:
                date_range_text = f"{date_from.strftime('%d/%m/%Y')} – {date_to.strftime('%d/%m/%Y')}"
            elif dates:
                min_dt = min(dates).strftime("%d/%m/%Y")
                max_dt = max(dates).strftime("%d/%m/%Y")
                date_range_text = min_dt if min_dt == max_dt else f"{min_dt} – {max_dt}"
            else:
                date_range_text = "Not specified"

            def _resolve_doc_amount(ext_row: ReceiptExtraction | None, norm_fields: list[dict]) -> Decimal | None:
                val = ext_row.extracted_amount if ext_row and ext_row.extracted_amount is not None else None
                if val is None and ext_row is not None:
                    val, _ = _consolidated_receipt_amount(ext_row, fields=norm_fields)
                return Decimal(val) if val is not None else None

            sorted_docs = [
                (amt, receipt, ext, fields)
                for amt, _idx, receipt, ext, fields in sorted(
                    (
                        (_resolve_doc_amount(ext, fields), idx, receipt, ext, fields)
                        for idx, (receipt, ext, fields) in enumerate(docs)
                    ),
                    key=lambda entry: (
                        entry[0] is None,
                        -(entry[0] if entry[0] is not None else Decimal("0")),
                        entry[1],
                    ),
                )
            ]

            group_total = Decimal("0.00")
            rows: list[dict] = []
            payment_totals: dict[str, tuple[int, Decimal]] = {}

            if kind == "temple":
                for sl_no, (amt_val, receipt, ext, fields) in enumerate(sorted_docs, start=1):
                    receipt_no = (
                        _field_lookup(fields, "receipt_number", "invoice_number", "receipt_code", "transaction_id")
                        or (ext.extracted_receipt_number if ext else None)
                        or "—"
                    )
                    date_str, _ = _receipt_date_display(fields, ext)
                    donor = (
                        _field_lookup(fields, "donor_name", "payer_name", "customer_name")
                        or (ext.extracted_donor if ext else None)
                        or (_ocr_status_placeholder(receipt) if ext is None else "—")
                    )
                    if amt_val is not None:
                        amt_dec = amt_val
                        group_total += amt_dec
                        amt_text = f"₹{amt_dec:,.2f}"
                    else:
                        amt_dec = Decimal("0.00")
                        amt_text = "—"

                    pm = (
                        _field_lookup(fields, "payment_method")
                        or (ext.extracted_payment_method if ext else None)
                        or ""
                    ).strip()
                    if pm:
                        cnt, pm_sum = payment_totals.get(pm, (0, Decimal("0.00")))
                        payment_totals[pm] = (cnt + 1, pm_sum + amt_dec)

                    rows.append({
                        "sl_no": sl_no,
                        "receipt_no": receipt_no,
                        "date": date_str,
                        "donor": donor,
                        "amount_text": amt_text,
                    })

            elif kind == "vegetable":
                sl_no = 1
                for rec_amt, receipt, ext, fields in sorted_docs:
                    receipt_no = (
                        _field_lookup(fields, "receipt_number", "invoice_number", "receipt_code", "transaction_id")
                        or (ext.extracted_receipt_number if ext else None)
                        or "—"
                    )
                    date_str, _ = _receipt_date_display(fields, ext)

                    if rec_amt is not None:
                        group_total += rec_amt

                    items = sorted(ext.items, key=lambda r: r.position) if ext else []
                    if items:
                        for item in items:
                            unit_p = _parse_decimal_amount(item.unit_price)
                            line_t = _parse_decimal_amount(item.total)
                            unit_str = f"₹{unit_p:,.2f}" if unit_p is not None else (item.unit_price or "—")
                            tot_str = f"₹{line_t:,.2f}" if line_t is not None else (item.total or "—")
                            rows.append({
                                "sl_no": sl_no,
                                "receipt_no": receipt_no,
                                "date": date_str,
                                "item": item.description or "—",
                                "quantity": item.quantity or "—",
                                "unit_price": unit_str,
                                "amount_text": tot_str,
                            })
                            sl_no += 1
                    else:
                        missing_label = _ocr_status_placeholder(receipt)
                        prod_name = _field_lookup(fields, "product_name", "description") or (missing_label if ext is None else receipt.original_filename)
                        qty_val = _field_lookup(fields, "quantity") or "—"
                        unit_raw = _field_lookup(fields, "unit_price")
                        unit_p = _parse_decimal_amount(unit_raw)
                        unit_str = f"₹{unit_p:,.2f}" if unit_p is not None else (unit_raw or "—")
                        tot_str = f"₹{Decimal(rec_amt):,.2f}" if rec_amt is not None else "—"
                        rows.append({
                            "sl_no": sl_no,
                            "receipt_no": receipt_no,
                            "date": date_str,
                            "item": prod_name,
                            "quantity": qty_val,
                            "unit_price": unit_str,
                            "amount_text": tot_str,
                        })
                        sl_no += 1

            else:
                for sl_no, (rec_amt, receipt, ext, fields) in enumerate(sorted_docs, start=1):
                    receipt_no = (
                        _field_lookup(fields, "receipt_number", "invoice_number", "receipt_code", "transaction_id")
                        or (ext.extracted_receipt_number if ext else None)
                        or "—"
                    )
                    date_str, _ = _receipt_date_display(fields, ext)
                    items = sorted(ext.items, key=lambda r: r.position) if ext else []
                    details = (
                        ", ".join(item.description for item in items if item.description)
                        or _field_lookup(fields, "product_name", "description", "additional_notes")
                        or (_ocr_status_placeholder(receipt) if ext is None else receipt.original_filename)
                    )
                    pay_method = (
                        _field_lookup(fields, "payment_method")
                        or (ext.extracted_payment_method if ext else None)
                        or "—"
                    )
                    if rec_amt is not None:
                        amt_dec = rec_amt
                        group_total += amt_dec
                        amt_text = f"₹{amt_dec:,.2f}"
                    else:
                        amt_text = "—"
                    rows.append({
                        "sl_no": sl_no,
                        "receipt_no": receipt_no,
                        "date": date_str,
                        "details": details,
                        "payment_method": pay_method,
                        "amount_text": amt_text,
                    })

            overall_total += group_total
            raw_texts = [
                {"filename": receipt.original_filename, "text": ext.raw_text}
                for receipt, ext, _ in docs
                if ext and ext.raw_text
            ] if include_raw_text else []
            payment_summary = ", ".join(
                f"{method}: {cnt} (₹{pm_sum:,.2f})"
                for method, (cnt, pm_sum) in sorted(payment_totals.items())
            )
            rendered_groups.append({
                "name": group["name"],
                "address": group["address"],
                "category_label": category_label,
                "kind": kind,
                "date_range": date_range_text,
                "receipt_count": len(docs),
                "total_text": f"₹{group_total:,.2f}",
                "payment_summary": payment_summary,
                "rows": rows,
                "raw_texts": raw_texts,
            })

    output = render_html_to_pdf(
        "consolidated_report.html",
        {
            "report_title": (report_title or "").strip() or "Consolidated Receipt Report",
            "generated_at": datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
            "batch_id": batch_id,
            "total_receipts": len(documents),
            "warnings": warnings,
            "groups": rendered_groups,
            "overall_total_text": f"₹{overall_total:,.2f}",
            "include_raw_text": include_raw_text,
            "has_appendix": False,
        },
    )

    return output, warnings
