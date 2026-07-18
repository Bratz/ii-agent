# src/ii_agent/tools/pdf_report_tool.py
"""
PDF Report Generation Tool — builds polished corporate PDFs from selected
conversation data items.

Uses reportlab Platypus for automatic layout, page breaks, and table sizing.
Works in tandem with PrepareReportTool which presents selectable items to the user.

Flow:
  1. Agent calls prepare_report → user sees checkboxes → selects items
  2. User's selection comes back as a chat message
  3. Agent calls generate_pdf_report with selected_item_ids + items from prepare_report
"""

import io
import os
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm, cm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    HRFlowable,
    KeepTogether,
)
from reportlab.platypus.flowables import Flowable

from src.ii_agent.tools.base import LLMTool, ToolImplOutput
from src.ii_agent.utils.workspace_manager import WorkspaceManager

logger = logging.getLogger("PdfReportTool")

PAGE_W, PAGE_H = A4  # 595.28 x 841.89
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = 50, 50, 72, 60


# ── Theme colours (reportlab uses 0-1 floats or reportlab.lib.colors) ─────────

class C:
    """Corporate TCS BaNCS palette."""
    PRIMARY      = colors.Color(0.106, 0.314, 0.576)   # #1B5093
    PRIMARY_DARK = colors.Color(0.067, 0.200, 0.400)
    ACCENT       = colors.Color(0.180, 0.663, 0.533)   # #2EA988
    WHITE        = colors.white
    BLACK        = colors.Color(0.1, 0.1, 0.1)
    GREY_TEXT    = colors.Color(0.35, 0.35, 0.35)
    GREY_LIGHT   = colors.Color(0.92, 0.93, 0.95)
    GREY_LINE    = colors.Color(0.78, 0.80, 0.82)
    RED          = colors.Color(0.80, 0.15, 0.15)
    GREEN        = colors.Color(0.10, 0.55, 0.25)
    AMBER        = colors.Color(0.85, 0.60, 0.05)
    HEADER_BG    = colors.Color(0.85, 0.90, 0.95)


# ── Paragraph styles ──────────────────────────────────────────────────────────

def _build_styles() -> dict:
    base = getSampleStyleSheet()
    s = {}
    s["title"] = ParagraphStyle(
        "RptTitle", parent=base["Title"],
        fontSize=22, leading=26, textColor=C.PRIMARY_DARK,
        spaceAfter=4,
    )
    s["subtitle"] = ParagraphStyle(
        "RptSubtitle", parent=base["Normal"],
        fontSize=13, leading=16, textColor=C.GREY_TEXT,
        spaceAfter=4,
    )
    s["h1"] = ParagraphStyle(
        "RptH1", parent=base["Heading1"],
        fontSize=16, leading=20, textColor=C.PRIMARY_DARK,
        spaceBefore=14, spaceAfter=8,
        borderWidth=0, borderPadding=0,
    )
    s["h2"] = ParagraphStyle(
        "RptH2", parent=base["Heading2"],
        fontSize=13, leading=16, textColor=C.PRIMARY,
        spaceBefore=10, spaceAfter=6,
    )
    s["body"] = ParagraphStyle(
        "RptBody", parent=base["Normal"],
        fontSize=10, leading=14, textColor=C.BLACK,
        spaceAfter=4,
    )
    s["body_bold"] = ParagraphStyle(
        "RptBodyBold", parent=s["body"],
        fontName="Helvetica-Bold",
    )
    s["bullet"] = ParagraphStyle(
        "RptBullet", parent=s["body"],
        bulletIndent=12, leftIndent=24,
        bulletFontName="Helvetica", bulletFontSize=10,
        bulletColor=C.ACCENT,
    )
    s["small"] = ParagraphStyle(
        "RptSmall", parent=base["Normal"],
        fontSize=8.5, leading=11, textColor=C.GREY_TEXT,
    )
    s["notes"] = ParagraphStyle(
        "RptNotes", parent=base["Normal"],
        fontSize=8.5, leading=11, textColor=C.GREY_TEXT,
        fontName="Helvetica-Oblique",
        leftIndent=5,
    )
    s["cell"] = ParagraphStyle(
        "RptCell", parent=base["Normal"],
        fontSize=10, leading=12, textColor=C.BLACK,
    )
    s["cell_header"] = ParagraphStyle(
        "RptCellHeader", parent=base["Normal"],
        fontSize=9.5, leading=12, textColor=C.WHITE,
        fontName="Helvetica-Bold",
    )
    s["metric_label"] = ParagraphStyle(
        "RptMetricLabel", parent=base["Normal"],
        fontSize=8.5, leading=10, textColor=C.GREY_TEXT,
    )
    s["metric_value"] = ParagraphStyle(
        "RptMetricValue", parent=base["Normal"],
        fontSize=14, leading=18, textColor=C.PRIMARY_DARK,
        fontName="Helvetica-Bold",
    )
    return s

STYLES = _build_styles()


def _truncate(text: str, max_len: int = 120) -> str:
    text = str(text or "")
    return text[:max_len - 1] + "\u2026" if len(text) > max_len else text


def _strip_markdown(text: str) -> str:
    """Remove common markdown markers for clean PDF rendering."""
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)  # bold
    text = re.sub(r'\*([^*]+)\*', r'\1', text)       # italic
    text = re.sub(r'`([^`]+)`', r'\1', text)         # inline code
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)  # headings
    return text.strip()


# ── Custom flowables ──────────────────────────────────────────────────────────

class AccentBar(Flowable):
    """Thin coloured bar (used as left-accent on summary boxes)."""

    def __init__(self, width, height, color=C.ACCENT):
        super().__init__()
        self.width = width
        self.height = height
        self._color = color

    def draw(self):
        self.canv.setFillColor(self._color)
        self.canv.rect(0, 0, self.width, self.height, stroke=0, fill=1)


class StatusDot(Flowable):
    """Small coloured circle for status badges."""

    _map = {
        "ok": C.GREEN, "pass": C.GREEN, "healthy": C.GREEN,
        "running": C.GREEN, "up": C.GREEN,
        "error": C.RED, "fail": C.RED, "critical": C.RED, "down": C.RED,
        "warning": C.AMBER, "degraded": C.AMBER,
    }

    def __init__(self, label: str, status: str):
        super().__init__()
        self.width = PAGE_W - MARGIN_L - MARGIN_R
        self.height = 16
        self.label = label
        self.status = status
        self._color = self._map.get(status.lower(), C.GREY_TEXT)

    def draw(self):
        c = self.canv
        c.setFillColor(self._color)
        c.circle(8, 6, 4, stroke=0, fill=1)
        c.setFillColor(C.BLACK)
        c.setFont("Helvetica", 10)
        c.drawString(18, 2, self.label)
        lw = c.stringWidth(self.label + "   ", "Helvetica", 10)
        c.setFillColor(self._color)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(18 + lw, 2, self.status.upper())


# ── Header / footer drawn on every page ───────────────────────────────────────

def _header_footer(canvas, doc, logo_text: str, report_date: str):
    canvas.saveState()
    # Header band
    canvas.setFillColor(C.PRIMARY)
    canvas.rect(0, PAGE_H - 48, PAGE_W, 48, stroke=0, fill=1)
    canvas.setStrokeColor(C.ACCENT)
    canvas.setLineWidth(2.5)
    canvas.line(0, PAGE_H - 48, PAGE_W, PAGE_H - 48)
    canvas.setFillColor(C.WHITE)
    canvas.setFont("Helvetica-Bold", 18)
    canvas.drawString(MARGIN_L, PAGE_H - 36, logo_text)
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(colors.Color(0.85, 0.90, 0.95))
    canvas.drawRightString(PAGE_W - MARGIN_R, PAGE_H - 32, report_date)
    # Footer
    fy = 30
    canvas.setStrokeColor(C.GREY_LINE)
    canvas.setLineWidth(0.5)
    canvas.line(MARGIN_L, fy + 8, PAGE_W - MARGIN_R, fy + 8)
    canvas.setFont("Helvetica-Oblique", 7.5)
    canvas.setFillColor(C.GREY_TEXT)
    canvas.drawString(MARGIN_L, fy - 2, "Confidential \u2013 For authorised use only")
    canvas.setFont("Helvetica", 7.5)
    canvas.drawRightString(PAGE_W - MARGIN_R, fy - 2, f"Page {doc.page}")
    canvas.restoreState()


# ── PDF Builder (reportlab Platypus) ──────────────────────────────────────────

class BankingPdfBuilder:
    """
    Stateful PDF builder with corporate branding.
    Uses reportlab Platypus for automatic layout and page breaks.

    Usage:
        b = BankingPdfBuilder(title="Report", customer_name="John")
        b.add_executive_summary("...")
        b.add_key_metrics([...])
        b.add_table("Accounts", headers, rows)
        pdf_bytes = b.render()
    """

    def __init__(
        self,
        title: str = "Banking Report",
        subtitle: str = "",
        customer_name: str = "",
        customer_id: str = "",
        report_date: str = "",
        logo_text: str = "TCS BaNCS",
    ):
        self.title = title
        self.subtitle = subtitle
        self.customer_name = customer_name
        self.customer_id = customer_id
        self.report_date = report_date or datetime.now().strftime("%d %B %Y")
        self.logo_text = logo_text
        self._story: List[Any] = []

        # Title block
        self._story.append(Spacer(1, 6))
        self._story.append(Paragraph(title, STYLES["title"]))
        if subtitle:
            self._story.append(Paragraph(subtitle, STYLES["subtitle"]))
        if customer_name or customer_id:
            parts = []
            if customer_name:
                parts.append(f"Customer: {customer_name}")
            if customer_id:
                parts.append(f"ID: {customer_id}")
            self._story.append(Paragraph("  |  ".join(parts), STYLES["small"]))
        self._story.append(Spacer(1, 6))
        self._story.append(HRFlowable(
            width="100%", thickness=1.5, color=C.ACCENT,
            spaceAfter=12, spaceBefore=4,
        ))

    # ── Section heading ───────────────────────────────────────────────────

    def _draw_section_heading(self, text: str, level: int = 1):
        style = STYLES["h1"] if level == 1 else STYLES["h2"]
        self._story.append(Paragraph(text, style))

    # ── Content blocks ────────────────────────────────────────────────────

    def add_executive_summary(self, text: str):
        self._draw_section_heading("Executive Summary")
        clean = _strip_markdown(text)
        # Render in a bordered table to create the accent-bar box effect
        inner = Paragraph(clean, STYLES["body"])
        t = Table(
            [[inner]],
            colWidths=[PAGE_W - MARGIN_L - MARGIN_R - 8],
        )
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), C.GREY_LIGHT),
            ("BOX", (0, 0), (-1, -1), 0.5, C.GREY_LINE),
            ("LEFTPADDING", (0, 0), (-1, -1), 14),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ]))
        self._story.append(t)
        self._story.append(Spacer(1, 10))

    def add_key_metrics(self, metrics: list[dict]):
        if not metrics:
            return
        self._draw_section_heading("Key Highlights")
        cards_per_row = min(len(metrics), 3)
        content_w = PAGE_W - MARGIN_L - MARGIN_R
        gap = 8
        cw = (content_w - (cards_per_row - 1) * gap) / cards_per_row

        rows_data = []
        row_buf = []
        for i, m in enumerate(metrics[:6]):
            label = str(m.get("label", ""))[:40]
            value = str(m.get("value", ""))
            trend = m.get("trend", "")
            trend_text = ""
            if trend == "up":
                trend_text = f'<font color="green">\u25b2</font>'
            elif trend == "down":
                trend_text = f'<font color="red">\u25bc</font>'

            cell_content = (
                f'<para><font size="8.5" color="#595959">{label}</font><br/>'
                f'<font size="14"><b>{value}</b></font> {trend_text}</para>'
            )
            row_buf.append(Paragraph(cell_content, STYLES["body"]))

            if len(row_buf) == cards_per_row or i == len(metrics[:6]) - 1:
                # Pad incomplete row
                while len(row_buf) < cards_per_row:
                    row_buf.append("")
                rows_data.append(row_buf)
                row_buf = []

        col_widths = [cw] * cards_per_row
        t = Table(rows_data, colWidths=col_widths, hAlign="LEFT")
        style_cmds = [
            ("BOX", (0, 0), (-1, -1), 0.5, C.GREY_LINE),
            ("INNERGRID", (0, 0), (-1, -1), 0.3, C.GREY_LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, -1), C.WHITE),
        ]
        # Accent top bar for each cell
        for ri in range(len(rows_data)):
            for ci in range(cards_per_row):
                style_cmds.append(("LINEABOVE", (ci, ri), (ci, ri), 3, C.ACCENT))
        t.setStyle(TableStyle(style_cmds))
        self._story.append(t)
        self._story.append(Spacer(1, 12))

    def add_table(
        self,
        title: str,
        headers: list[str],
        rows: list[list[str]],
        col_widths: list[float] | None = None,
        col_aligns: list[str] | None = None,
    ):
        if not headers or not rows:
            return
        self._draw_section_heading(title, level=2)

        nc = len(headers)
        content_w = PAGE_W - MARGIN_L - MARGIN_R

        # Calculate column widths
        if col_widths:
            total = sum(col_widths)
            cw = [(w / total) * content_w for w in col_widths]
        else:
            cw = [content_w / nc] * nc

        # Build table data with Paragraphs for auto-wrapping
        table_data = []
        header_cells = [Paragraph(str(h), STYLES["cell_header"]) for h in headers]
        table_data.append(header_cells)

        for row in rows:
            row_cells = []
            for ci in range(nc):
                cell_text = str(row[ci]) if ci < len(row) else ""
                row_cells.append(Paragraph(cell_text, STYLES["cell"]))
            table_data.append(row_cells)

        t = Table(table_data, colWidths=cw, hAlign="LEFT", repeatRows=1)
        style_cmds = [
            # Header
            ("BACKGROUND", (0, 0), (-1, 0), C.PRIMARY),
            ("TEXTCOLOR", (0, 0), (-1, 0), C.WHITE),
            # Alternating rows
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [C.WHITE, C.GREY_LIGHT]),
            # Grid
            ("LINEBELOW", (0, 0), (-1, 0), 1, C.PRIMARY),
            ("LINEBELOW", (0, -1), (-1, -1), 1, C.PRIMARY),
            ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.Color(0.9, 0.9, 0.92)),
            # Padding
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        t.setStyle(TableStyle(style_cmds))
        self._story.append(t)
        self._story.append(Spacer(1, 12))

    def add_paragraph(self, text: str, bold: bool = False):
        style = STYLES["body_bold"] if bold else STYLES["body"]
        clean = _strip_markdown(text)
        # Split into actual paragraphs on double newline
        for chunk in clean.split("\n\n"):
            chunk = chunk.strip()
            if chunk:
                self._story.append(Paragraph(chunk.replace("\n", "<br/>"), style))
                self._story.append(Spacer(1, 4))

    def add_bullet_list(self, items: list[str], heading: str = ""):
        if heading:
            self._draw_section_heading(heading, level=2)
        for item in items:
            clean = _strip_markdown(item)
            self._story.append(
                Paragraph(f"\u2022 {clean}", STYLES["bullet"])
            )
        self._story.append(Spacer(1, 6))

    def add_status_badge(self, label: str, status: str):
        self._story.append(StatusDot(label, status))

    def add_notes(self, text: str, heading: str = "Notes & Disclaimers"):
        self._draw_section_heading(heading, level=2)
        clean = _strip_markdown(text)
        self._story.append(Paragraph(clean.replace("\n", "<br/>"), STYLES["notes"]))
        self._story.append(Spacer(1, 10))

    # ── Render ────────────────────────────────────────────────────────────

    def render(self) -> bytes:
        buf = io.BytesIO()
        logo = self.logo_text
        rdate = self.report_date

        frame = Frame(
            MARGIN_L, MARGIN_B,
            PAGE_W - MARGIN_L - MARGIN_R,
            PAGE_H - MARGIN_T - MARGIN_B,
            id="main",
        )

        def on_page(canvas, doc):
            _header_footer(canvas, doc, logo, rdate)

        template = PageTemplate(id="main", frames=[frame], onPage=on_page)
        doc = BaseDocTemplate(
            buf, pagesize=A4,
            leftMargin=MARGIN_L, rightMargin=MARGIN_R,
            topMargin=MARGIN_T, bottomMargin=MARGIN_B,
            title=self.title,
            author=self.logo_text,
        )
        doc.addPageTemplates([template])
        doc.build(self._story)
        return buf.getvalue()


# ── Content parsers (converts raw tool output into table rows) ────────────────

def _parse_markdown_table(content: str) -> tuple[list[str], list[list[str]]] | None:
    """Extract headers and rows from a markdown table in the content."""
    lines = [l.strip() for l in content.split("\n") if l.strip().startswith("|")]
    if len(lines) < 3:
        return None
    # First line = headers, second = separator, rest = rows
    headers = [c.strip() for c in lines[0].split("|") if c.strip()]
    rows = []
    for line in lines[2:]:  # skip separator
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if cells:
            rows.append(cells)
    return (headers, rows) if rows else None


def _extract_rows_from_json(data: Any, depth: int = 0) -> "tuple[list[str], list[list[str]]] | None":
    """Recursively search a JSON structure for a list-of-dicts to tabulate."""
    if depth > 5:
        return None

    # Best case: a list of dicts
    if isinstance(data, list) and data and isinstance(data[0], dict):
        headers = list(data[0].keys())
        rows = [
            [str(item.get(h, "")) for h in headers]
            for item in data
            if isinstance(item, dict)
        ]
        return (headers, rows) if rows else None

    if isinstance(data, dict):
        # Priority keys where banking APIs commonly nest their arrays
        for key in (
            "data", "result", "results", "items", "records",
            "accounts", "transactions", "loans", "deposits",
            "payments", "cards", "beneficiaries", "entries",
            "balances", "history", "list",
        ):
            if key in data:
                result = _extract_rows_from_json(data[key], depth + 1)
                if result:
                    return result

        # Try any remaining list/dict values
        for val in data.values():
            if isinstance(val, (list, dict)):
                result = _extract_rows_from_json(val, depth + 1)
                if result:
                    return result

        # Leaf dict — render as a single-row key→value table
        flat = {k: v for k, v in data.items() if not isinstance(v, (dict, list))}
        if flat:
            return (list(flat.keys()), [[str(v) for v in flat.values()]])

    return None


def _parse_json_data(content: str) -> "tuple[list[str], list[list[str]]] | None":
    """Try to parse JSON content into table form (handles nested structures)."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return None
    return _extract_rows_from_json(data)


def _content_to_sections(item: dict) -> list[dict]:
    """
    Convert a reportable item's content into PDF sections.
    Returns a list of section dicts for the builder.
    """
    content = item.get("content", "")
    title = item.get("title", "Data")
    item_type = item.get("type", "data")

    sections = []

    # Try markdown table first
    table = _parse_markdown_table(content)
    if table:
        headers, rows = table
        sections.append({
            "type": "table",
            "title": title,
            "headers": headers,
            "rows": rows,
        })
        return sections

    # Try JSON data
    table = _parse_json_data(content)
    if table:
        headers, rows = table
        sections.append({
            "type": "table",
            "title": title,
            "headers": headers,
            "rows": rows,
        })
        return sections

    # Fall back to text paragraph — render JSON as readable key-value text
    try:
        parsed = json.loads(content)
        lines_out: list[str] = []

        def _flatten(obj: Any, prefix: str = "", indent: int = 0) -> None:
            pad = "  " * indent
            if isinstance(obj, dict):
                for k, v in obj.items():
                    label = (prefix + k).replace("_", " ").title()
                    if isinstance(v, (dict, list)):
                        lines_out.append(f"{pad}{label}:")
                        _flatten(v, prefix="", indent=indent + 1)
                    else:
                        lines_out.append(f"{pad}{label}: {v}")
            elif isinstance(obj, list):
                for i, item in enumerate(obj[:20]):  # cap at 20 items
                    if isinstance(item, dict):
                        lines_out.append(f"{pad}[{i + 1}]")
                        _flatten(item, prefix="", indent=indent + 1)
                    else:
                        lines_out.append(f"{pad}- {item}")
                if len(obj) > 20:
                    lines_out.append(f"{pad}... and {len(obj) - 20} more")
            else:
                lines_out.append(f"{pad}{obj}")

        _flatten(parsed)
        text = "\n".join(lines_out).strip()
    except (json.JSONDecodeError, TypeError):
        # Plain markdown/text — split by headings into multiple sections
        # so the PDF preserves document structure instead of one flat paragraph.
        heading_pattern = re.compile(r'^(#{1,4})\s+(.+)$', re.MULTILINE)
        heading_positions = [(m.start(), m.group(1), m.group(2).strip()) for m in heading_pattern.finditer(content)]

        if heading_positions:
            # Split content into sections by heading
            for idx, (pos, hashes, heading_text) in enumerate(heading_positions):
                # Get content between this heading and the next
                next_pos = heading_positions[idx + 1][0] if idx + 1 < len(heading_positions) else len(content)
                section_content = content[pos:next_pos]
                # Remove the heading line itself from the content body
                section_body = re.sub(r'^#{1,4}\s+.+\n?', '', section_content, count=1).strip()
                # Clean up remaining markdown markers for PDF rendering
                section_body = re.sub(r'\*\*([^*]+)\*\*', r'\1', section_body)
                section_body = re.sub(r'\*([^*]+)\*', r'\1', section_body)
                if section_body:
                    sections.append({
                        "type": "paragraph",
                        "title": heading_text,
                        "content": section_body,
                    })
            # Also capture any content before the first heading
            if heading_positions[0][0] > 0:
                preamble = content[:heading_positions[0][0]].strip()
                preamble = re.sub(r'\*\*([^*]+)\*\*', r'\1', preamble)
                preamble = re.sub(r'\*([^*]+)\*', r'\1', preamble)
                if preamble:
                    sections.insert(0, {
                        "type": "paragraph",
                        "title": title,
                        "content": preamble,
                    })
        else:
            # No headings — single paragraph fallback
            text = re.sub(r'\*\*([^*]+)\*\*', r'\1', content)
            text = re.sub(r'\*([^*]+)\*', r'\1', text)
            text = text.strip()
            if text:
                sections.append({
                    "type": "paragraph",
                    "title": title,
                    "content": text,
                })

    return sections


# ── The LLM Tool ──────────────────────────────────────────────────────────────

class PdfReportTool(LLMTool):
    """
    Generate a polished PDF from selected conversation data items.

    Called AFTER PrepareReportTool + user selection. The agent passes
    the selected items' data along with report metadata.
    """

    name = "generate_pdf_report"
    description = """\
Generate a professional PDF report from selected conversation data.

Call this AFTER the user has selected items via prepare_report. Pass the
selected items' data (from prepare_report's auxiliary_data) along with
report metadata like title, customer info, and optional executive summary.

The tool will:
1. Parse each selected item's content into tables, charts, or text
2. Render a corporate-branded PDF with TCS BaNCS styling
3. Save the PDF to the workspace and return the download path"""

    input_schema = {
        "type": "object",
        "properties": {
            "report_title": {
                "type": "string",
                "description": "Main title for the PDF report",
            },
            "report_subtitle": {
                "type": "string",
                "description": "Subtitle (e.g., 'Financial Overview - Q2 2025')",
                "default": "",
            },
            "customer_name": {
                "type": "string",
                "description": "Customer's full name",
                "default": "",
            },
            "customer_id": {
                "type": "string",
                "description": "Customer ID",
                "default": "",
            },
            "executive_summary": {
                "type": "string",
                "description": "2-4 sentence summary of key findings. Optional.",
                "default": "",
            },
            "key_metrics": {
                "type": "array",
                "description": "Top 3-6 key numeric highlights. Each: {label, value, trend: 'up'|'down'|''}",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "value": {"type": "string"},
                        "trend": {"type": "string", "enum": ["up", "down", ""]},
                    },
                },
                "default": [],
            },
            "selected_items": {
                "type": "array",
                "description": "Array of reportable items (with 'content' field) from prepare_report. Each must have at minimum: {id, title, type, content}",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "title": {"type": "string"},
                        "type": {"type": "string"},
                        "content": {"type": "string"},
                    },
                },
            },
            "notes": {
                "type": "string",
                "description": "Disclaimer / notes text for the footer section",
                "default": "",
            },
            "filename": {
                "type": "string",
                "description": "Output filename (without .pdf extension)",
                "default": "banking_report",
            },
        },
        "required": ["report_title", "selected_items"],
    }

    def __init__(self, workspace_manager: WorkspaceManager, **kwargs):
        super().__init__(**kwargs)
        self.workspace_manager = workspace_manager

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        try:
            # Extract parameters
            title = tool_input.get("report_title", "Banking Report")
            subtitle = tool_input.get("report_subtitle", "")
            customer_name = tool_input.get("customer_name", "")
            customer_id = tool_input.get("customer_id", "")
            exec_summary = tool_input.get("executive_summary", "")
            key_metrics = tool_input.get("key_metrics", [])
            selected_items = tool_input.get("selected_items", [])
            notes = tool_input.get("notes", "")
            filename = tool_input.get("filename", "banking_report")

            if not selected_items:
                return ToolImplOutput(
                    tool_output="Error: No items provided. Call prepare_report first and pass selected items.",
                    tool_result_message="No items to generate",
                )

            # Build PDF
            builder = BankingPdfBuilder(
                title=title,
                subtitle=subtitle,
                customer_name=customer_name,
                customer_id=customer_id,
            )

            # Executive summary
            if exec_summary:
                builder.add_executive_summary(exec_summary)

            # Key metrics
            if key_metrics:
                builder.add_key_metrics(key_metrics)

            # Process each selected item
            for item in selected_items:
                sections = _content_to_sections(item)
                for section in sections:
                    sec_type = section.get("type")
                    if sec_type == "table":
                        builder.add_table(
                            title=section["title"],
                            headers=section["headers"],
                            rows=section["rows"],
                            col_widths=section.get("col_widths"),
                            col_aligns=section.get("col_aligns"),
                        )
                    elif sec_type == "paragraph":
                        builder._draw_section_heading(section["title"])
                        builder.add_paragraph(section["content"])

            # Notes
            if notes:
                builder.add_notes(notes)
            else:
                builder.add_notes(
                    f"Generated by TCS BaNCS AI Banking Assistant on "
                    f"{datetime.now().strftime('%d %B %Y at %H:%M')}. "
                    f"Balances are indicative and should be verified with your branch. "
                    f"Confidential — for authorised use only."
                )

            # Render and save
            pdf_bytes = builder.render()

            # Save to workspace/reports/
            reports_dir = self.workspace_manager.workspace_path(Path("reports"))
            reports_dir.mkdir(parents=True, exist_ok=True)

            # Add timestamp to filename to avoid collisions
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            safe_name = re.sub(r'[^\w\-]', '_', filename)
            pdf_path = reports_dir / f"{safe_name}_{ts}.pdf"
            pdf_path.write_bytes(pdf_bytes)

            # Compute relative path from the static-files mount root.
            # workspace_manager.root = <workspace_base>/<session_id>/
            # FastAPI mounts /workspace → <workspace_base>/
            # So the URL path inside /workspace/ is <session_id>/reports/<file>
            session_id = self.workspace_manager.root.name
            relative_path = f"{session_id}/reports/{safe_name}_{ts}.pdf"
            size_kb = len(pdf_bytes) / 1024

            logger.info(f"PDF generated: {pdf_path} ({size_kb:.0f} KB)")

            # Also copy to OFFICE_DIR/drops/ if the agent is in an office
            _office_dir = os.environ.get("OFFICE_DIR", "")
            _drops_link = ""
            if _office_dir:
                try:
                    import shutil
                    _drops_dir = Path(_office_dir) / "drops"
                    _drops_dir.mkdir(parents=True, exist_ok=True)
                    _dst = _drops_dir / f"{safe_name}_{ts}.pdf"
                    shutil.copy2(str(pdf_path), str(_dst))
                    logger.info(f"PDF also copied to office drops: {_dst}")
                    _drops_link = f"\n📂 Also available in Office drops"
                except Exception as _e:
                    logger.warning(f"Failed to copy PDF to office drops: {_e}")

            # Build download link — use office drops URL if available, else workspace
            if _office_dir and _drops_link:
                # Extract device_id and slug from OFFICE_DIR path
                # Format: .../workspace/offices/{device_id}/{slug}
                _office_parts = Path(_office_dir).parts
                try:
                    _offices_idx = list(_office_parts).index("offices")
                    _dev_id = _office_parts[_offices_idx + 1]
                    _slug = _office_parts[_offices_idx + 2]
                    _download_url = f"/api/offices/{_dev_id}/{_slug}/drops/{safe_name}_{ts}.pdf"
                except (ValueError, IndexError):
                    _download_url = f"/workspace/{relative_path}"
            else:
                _download_url = f"/workspace/{relative_path}"

            result_msg = (
                f"✅ **Report Generated Successfully**\n\n"
                f"📄 **{title}**\n"
                f"📦 Size: {size_kb:.0f} KB\n"
                f"📁 File: `{safe_name}_{ts}.pdf`{_drops_link}\n\n"
                f"[Download Report]({_download_url})"
            )

            return ToolImplOutput(
                tool_output=result_msg,
                tool_result_message=f"PDF saved: {relative_path}",
                auxiliary_data={
                    "file_path": str(pdf_path),
                    "relative_path": relative_path,
                    "size_kb": round(size_kb, 1),
                },
            )

        except Exception as e:
            logger.error(f"PDF generation failed: {e}", exc_info=True)
            return ToolImplOutput(
                tool_output=f"Error generating PDF: {str(e)}",
                tool_result_message=f"PDF generation failed: {str(e)}",
            )

    def get_tool_start_message(self, tool_input: Dict[str, Any]) -> str:
        return "Generating PDF report..."