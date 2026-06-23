"""
Mineral PDF MCP Server (Port 8002)
Tools: extract_resources(pdf_url)
"""

import io
import httpx
from pypdf import PdfReader
from fastmcp import FastMCP

mcp = FastMCP("Mineral PDF MCP", version="1.0.0")

# ---------------------------------------------------------------------------
# Default public Pilbara Minerals NI 43-101 / JORC resource PDF (demo)
# ---------------------------------------------------------------------------
DEFAULT_PDF_URL = (
    "https://www.pilbaraminerals.com.au/site/PDF/1453_0/"
    "PilbaraMineralsLimitedPilgangooraResourceReserveStatement30June2024"
)

# Additional fallback public PDFs
FALLBACK_PDF_URLS = [
    "https://www.pilbaraminerals.com.au/site/content/pdf/investor-centre/"
    "annual-reports/2024-annual-report.pdf",
    "https://www.pilbaraminerals.com.au/site/PDF/1453_0/"
    "PilbaraMineralsLimitedPilgangooraResourceReserveStatement30June2024",
]

# Keywords that indicate mineral resource / reserve statements
RESOURCE_KEYWORDS = ["Indicated", "Inferred", "Measured", "Reserve", "Resource", "Mineral"]


def _extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract full raw text from PDF bytes using pypdf."""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        pages: list[str] = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                pages.append(text)
        return "\n".join(pages)
    except Exception:
        return ""


def _find_resource_blocks(text: str, context_chars: int = 500) -> list[str]:
    """
    Find text blocks that contain 'Indicated' or 'Inferred' keywords.
    Returns surrounding context (± context_chars) for each hit.
    """
    blocks: list[str] = []
    lower_text = text.lower()
    targets = ["indicated", "inferred", "measured", "resource", "reserve"]

    for keyword in targets:
        idx = 0
        while True:
            idx = lower_text.find(keyword, idx)
            if idx == -1:
                break
            start = max(0, idx - context_chars)
            end = min(len(text), idx + len(keyword) + context_chars)
            block = text[start:end].strip()
            if block and len(block) > 50:
                blocks.append(block)
            idx += len(keyword)

    # Deduplicate
    seen = set()
    unique: list[str] = []
    for b in blocks:
        if b not in seen:
            seen.add(b)
            unique.append(b)

    return unique


# ---------------------------------------------------------------------------
# Tool: extract_resources
# ---------------------------------------------------------------------------
@mcp.tool()
def extract_resources(pdf_url: str = "") -> dict:
    """
    Extract mineral resource/reserve text blocks from a mining PDF document.
    Only returns text blocks containing 'Indicated' or 'Inferred' keywords.

    Args:
        pdf_url: URL of the PDF document. If empty, uses a default Pilbara Minerals
                 NI 43-101 / JORC resource statement PDF.

    Returns:
        dict with keys: pdf_url, text_blocks[], total_blocks, success
    """
    url = pdf_url.strip() if pdf_url and pdf_url.strip() else DEFAULT_PDF_URL
    urls_to_try = [url] + FALLBACK_PDF_URLS

    for attempt_url in urls_to_try:
        try:
            resp = httpx.get(attempt_url, timeout=10.0, follow_redirects=True)
            resp.raise_for_status()

            full_text = _extract_text_from_pdf(resp.content)
            if not full_text:
                continue

            blocks = _find_resource_blocks(full_text, context_chars=500)
            if blocks:
                return {
                    "pdf_url": attempt_url,
                    "text_blocks": blocks[:20],  # limit to 20 blocks to avoid huge payloads
                    "total_blocks": len(blocks),
                    "success": True,
                }
        except Exception:
            continue

    return {
        "pdf_url": url,
        "text_blocks": [],
        "total_blocks": 0,
        "success": False,
    }


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    mcp.run(transport="sse", host="0.0.0.0", port=8002)
