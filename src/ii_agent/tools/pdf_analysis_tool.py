# src/ii_agent/tools/pdf_analysis_tool.py
"""
PDF Analysis Tool — AI-powered PDF analysis replicating OpenClaw's pdf tool.

Accepts file paths, workspace paths, or URLs. Sends to Anthropic natively
(document blocks with beta header) or falls back to pymupdf text extraction
+ LLM analysis.

Reference: openclaw/src/agents/tools/pdf-tool.ts
"""

import base64
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pymupdf
import requests as http_requests

from src.ii_agent.tools.base import LLMTool, ToolImplOutput

logger = logging.getLogger("PdfAnalysisTool")

# ── Constants (matching OpenClaw) ─────────────────────────────────────────────

DEFAULT_PROMPT = "Analyze this PDF document."
DEFAULT_MAX_PDFS = 10
DEFAULT_MAX_BYTES_MB = 10
DEFAULT_MAX_PAGES = 20
PDF_MIN_TEXT_CHARS = 200
ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_BETA_HEADER = "pdfs-2024-09-25"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-4-5"
DEFAULT_MAX_TOKENS = 4096


# ── Helpers ───────────────────────────────────────────────────────────────────

def parse_page_range(range_str: str, max_pages: int = DEFAULT_MAX_PAGES) -> List[int]:
    """Parse page range string into sorted list of 1-based page numbers.

    Supports: "1-5", "3", "1-3,7-9", "1,3,5"
    """
    pages = set()
    for part in range_str.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            try:
                start_s, end_s = part.split("-", 1)
                start, end = int(start_s.strip()), int(end_s.strip())
                pages.update(range(start, end + 1))
            except ValueError:
                continue
        else:
            try:
                pages.add(int(part.strip()))
            except ValueError:
                continue
    return sorted(p for p in pages if 1 <= p <= max_pages)


def _load_pdf_from_url(url: str, max_bytes: int) -> bytes:
    """Download a PDF from a URL."""
    resp = http_requests.get(url, timeout=30, stream=True)
    resp.raise_for_status()
    content = resp.content
    if len(content) > max_bytes:
        raise ValueError(
            f"PDF at {url} is {len(content) / 1_000_000:.1f}MB, "
            f"exceeds limit of {max_bytes / 1_000_000:.0f}MB"
        )
    return content


def _load_pdf_from_path(file_path: Path, max_bytes: int) -> bytes:
    """Load a PDF from a local file path."""
    if not file_path.exists():
        raise FileNotFoundError(f"PDF not found: {file_path}")
    if not file_path.is_file():
        raise ValueError(f"Not a file: {file_path}")
    size = file_path.stat().st_size
    if size > max_bytes:
        raise ValueError(
            f"PDF {file_path.name} is {size / 1_000_000:.1f}MB, "
            f"exceeds limit of {max_bytes / 1_000_000:.0f}MB"
        )
    return file_path.read_bytes()


def _extract_text_pymupdf(
    buffer: bytes,
    page_numbers: Optional[List[int]] = None,
    max_pages: int = DEFAULT_MAX_PAGES,
) -> str:
    """Extract text from PDF using pymupdf."""
    doc = pymupdf.open(stream=buffer, filetype="pdf")
    try:
        total_pages = len(doc)
        if page_numbers:
            effective = [p for p in page_numbers if 1 <= p <= total_pages][:max_pages]
        else:
            effective = list(range(1, min(total_pages, max_pages) + 1))

        parts = []
        for page_num in effective:
            page = doc.load_page(page_num - 1)  # 0-indexed
            text = page.get_text("text").strip()
            if text:
                parts.append(f"--- Page {page_num} ---\n{text}")
        return "\n\n".join(parts)
    finally:
        doc.close()


def _anthropic_native_pdf(
    api_key: str,
    pdf_buffers: List[Tuple[bytes, str]],
    prompt: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> str:
    """Send PDFs to Anthropic using native document blocks (beta API)."""
    content_blocks = []
    for buffer, filename in pdf_buffers:
        b64 = base64.standard_b64encode(buffer).decode("ascii")
        content_blocks.append({
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": b64,
            },
        })
    content_blocks.append({"type": "text", "text": prompt})

    headers = {
        "x-api-key": api_key,
        "anthropic-beta": ANTHROPIC_BETA_HEADER,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type": "application/json",
    }
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": content_blocks}],
    }

    resp = http_requests.post(ANTHROPIC_API_URL, headers=headers, json=body, timeout=120)
    resp.raise_for_status()
    data = resp.json()

    # Extract text from response
    text_parts = []
    for block in data.get("content", []):
        if block.get("type") == "text":
            text_parts.append(block["text"])
    return "\n".join(text_parts)


def _anthropic_text_analysis(
    api_key: str,
    extracted_text: str,
    prompt: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> str:
    """Send extracted text to Anthropic for analysis (fallback path)."""
    headers = {
        "x-api-key": api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type": "application/json",
    }
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{
            "role": "user",
            "content": f"Here is the text extracted from a PDF document:\n\n{extracted_text}\n\n{prompt}",
        }],
    }

    resp = http_requests.post(ANTHROPIC_API_URL, headers=headers, json=body, timeout=120)
    resp.raise_for_status()
    data = resp.json()

    text_parts = []
    for block in data.get("content", []):
        if block.get("type") == "text":
            text_parts.append(block["text"])
    return "\n".join(text_parts)


# ── Tool Class ────────────────────────────────────────────────────────────────

class PdfAnalysisTool(LLMTool):
    """AI-powered PDF analysis tool — replicates OpenClaw's pdf tool."""

    name = "pdf"
    description = (
        "Analyze one or more PDF documents with AI. Supports file paths, "
        "workspace paths, and URLs. Use 'pdf' for a single document or "
        "'pdfs' for multiple (up to 10). Optionally filter by page range."
    )
    input_schema = {
        "type": "object",
        "properties": {
            "pdf": {
                "type": "string",
                "description": "Single PDF file path or URL",
            },
            "pdfs": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Multiple PDF file paths or URLs (up to 10)",
            },
            "pages": {
                "type": "string",
                "description": "Page range to analyze, e.g. '1-5', '1,3,7-9'",
            },
            "prompt": {
                "type": "string",
                "description": "What to analyze in the PDF (default: general analysis)",
            },
            "max_bytes_mb": {
                "type": "number",
                "description": "Max file size per PDF in MB (default: 10)",
            },
        },
    }

    def __init__(
        self,
        workspace_manager=None,
        api_key: Optional[str] = None,
    ):
        super().__init__()
        self.workspace_manager = workspace_manager
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")

    def run_impl(
        self,
        tool_input: Dict[str, Any],
        message_history=None,
    ) -> ToolImplOutput:
        # ── 1. Normalize inputs ──────────────────────────────────────
        pdf_single = tool_input.get("pdf")
        pdf_list = tool_input.get("pdfs", [])
        if isinstance(pdf_list, str):
            pdf_list = [pdf_list]

        all_pdfs = []
        if pdf_single:
            all_pdfs.append(pdf_single)
        all_pdfs.extend(pdf_list)

        # Deduplicate preserving order
        seen = set()
        unique_pdfs = []
        for p in all_pdfs:
            if p not in seen:
                seen.add(p)
                unique_pdfs.append(p)
        all_pdfs = unique_pdfs[:DEFAULT_MAX_PDFS]

        if not all_pdfs:
            return ToolImplOutput(
                tool_output="Error: No PDF file specified. Provide 'pdf' or 'pdfs' parameter.",
                tool_result_message="No PDF provided",
            )

        prompt = tool_input.get("prompt", DEFAULT_PROMPT)
        pages_str = tool_input.get("pages")
        max_bytes = int(tool_input.get("max_bytes_mb", DEFAULT_MAX_BYTES_MB)) * 1_000_000

        # ── 2. Parse page range ──────────────────────────────────────
        page_numbers = None
        if pages_str:
            page_numbers = parse_page_range(pages_str, DEFAULT_MAX_PAGES)
            if not page_numbers:
                return ToolImplOutput(
                    tool_output=f"Error: Invalid page range '{pages_str}'.",
                    tool_result_message="Invalid page range",
                )

        # ── 3. Load PDFs ─────────────────────────────────────────────
        loaded: List[Tuple[bytes, str]] = []
        for pdf_path in all_pdfs:
            try:
                if pdf_path.startswith(("http://", "https://")):
                    buffer = _load_pdf_from_url(pdf_path, max_bytes)
                    filename = pdf_path.split("/")[-1].split("?")[0] or "document.pdf"
                elif self.workspace_manager and not os.path.isabs(pdf_path):
                    full_path = self.workspace_manager.workspace_path(Path(pdf_path))
                    buffer = _load_pdf_from_path(full_path, max_bytes)
                    filename = full_path.name
                else:
                    buffer = _load_pdf_from_path(Path(pdf_path), max_bytes)
                    filename = Path(pdf_path).name
                loaded.append((buffer, filename))
            except Exception as e:
                return ToolImplOutput(
                    tool_output=f"Error loading PDF '{pdf_path}': {e}",
                    tool_result_message=f"Failed to load {pdf_path}",
                )

        if not self.api_key:
            return ToolImplOutput(
                tool_output="Error: No Anthropic API key available for PDF analysis.",
                tool_result_message="Missing API key",
            )

        # ── 4. Try Anthropic native PDF ──────────────────────────────
        # Native path doesn't support page filtering, so skip if pages specified
        if not page_numbers:
            try:
                logger.info(
                    "PDF analysis: trying Anthropic native for %d document(s)",
                    len(loaded),
                )
                result_text = _anthropic_native_pdf(
                    api_key=self.api_key,
                    pdf_buffers=loaded,
                    prompt=prompt,
                )
                filenames = ", ".join(f for _, f in loaded)
                return ToolImplOutput(
                    tool_output=result_text,
                    tool_result_message=f"Analyzed {len(loaded)} PDF(s): {filenames}",
                )
            except Exception as e:
                logger.warning("Anthropic native PDF failed, falling back to text extraction: %s", e)

        # ── 5. Fallback: pymupdf text extraction + LLM ───────────────
        logger.info("PDF analysis: using pymupdf text extraction fallback")
        all_text_parts = []
        for buffer, filename in loaded:
            try:
                text = _extract_text_pymupdf(buffer, page_numbers, DEFAULT_MAX_PAGES)
                if text.strip():
                    all_text_parts.append(f"=== {filename} ===\n{text}")
                else:
                    all_text_parts.append(f"=== {filename} ===\n(No extractable text found)")
            except Exception as e:
                all_text_parts.append(f"=== {filename} ===\n(Extraction error: {e})")

        combined_text = "\n\n".join(all_text_parts)

        if len(combined_text.strip()) < PDF_MIN_TEXT_CHARS:
            return ToolImplOutput(
                tool_output=(
                    f"PDF has very little extractable text ({len(combined_text.strip())} chars). "
                    "The document may be scanned/image-based. "
                    "Try without page filtering to use native Anthropic PDF analysis."
                ),
                tool_result_message="Insufficient text extracted",
            )

        # Send extracted text to LLM for analysis
        try:
            result_text = _anthropic_text_analysis(
                api_key=self.api_key,
                extracted_text=combined_text[:50000],  # Cap at 50K chars
                prompt=prompt,
            )
            filenames = ", ".join(f for _, f in loaded)
            pages_note = f" (pages {pages_str})" if pages_str else ""
            return ToolImplOutput(
                tool_output=result_text,
                tool_result_message=f"Analyzed {len(loaded)} PDF(s){pages_note}: {filenames}",
            )
        except Exception as e:
            return ToolImplOutput(
                tool_output=f"Error during PDF analysis: {e}",
                tool_result_message="Analysis failed",
            )
