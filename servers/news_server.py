"""
Mining News MCP Server (Port 8001)
Tools: search(query, days) / fetch_article(url)
"""

import time
import feedparser
import httpx
from fastmcp import FastMCP

mcp = FastMCP("Mining News MCP", version="1.0.0")

# ---------------------------------------------------------------------------
# RSS feed sources (all public mining news)
# ---------------------------------------------------------------------------
RSS_FEEDS = [
    "http://feeds.feedburner.com/miningcom/feed",
    "https://www.mining.com/feed/",
    "https://www.miningweekly.com/rss/breaking-news",
]


def _fetch_feed(url: str, timeout: float = 5.0) -> list[dict]:
    """Fetch a single RSS feed and return a list of normalized entries."""
    try:
        resp = httpx.get(url, timeout=timeout, follow_redirects=True)
        resp.raise_for_status()
    except Exception:
        return []

    feed = feedparser.parse(resp.text)
    entries: list[dict] = []
    for e in feed.entries:
        entries.append(
            {
                "title": getattr(e, "title", ""),
                "summary": getattr(e, "summary", ""),
                "url": getattr(e, "link", ""),
                "publish_date": getattr(e, "published", "") or getattr(e, "updated", ""),
            }
        )
    return entries


def _match_keywords(text: str, query: str) -> bool:
    """Simple case-insensitive keyword match."""
    q_lower = query.lower()
    return q_lower in text.lower()


# ---------------------------------------------------------------------------
# Tool: search
# ---------------------------------------------------------------------------
@mcp.tool()
def search(query: str, days: int = 7) -> dict:
    """
    Search mining news by keyword, returning entries from the last `days` days.

    Args:
        query:  Keyword or phrase to search for (e.g. 'lithium', 'copper')
        days:  Number of past days to include (default 7)

    Returns:
        dict with keys: query, days, total, articles[]
    """
    now = time.time()
    cutoff_secs = days * 86400
    results: list[dict] = []

    for url in RSS_FEEDS:
        try:
            for entry in _fetch_feed(url, timeout=5.0):
                title = entry.get("title", "")
                summary = entry.get("summary", "")

                if not _match_keywords(title, query) and not _match_keywords(summary, query):
                    continue

                # Parse publish date for time filtering (best-effort)
                pub_str = entry.get("publish_date", "")
                try:
                    from email.utils import parsedate_to_datetime

                    pub_ts = parsedate_to_datetime(pub_str).timestamp()
                except Exception:
                    pub_ts = now  # if we can't parse, include it

                if now - pub_ts > cutoff_secs:
                    continue

                results.append(
                    {
                        "title": title,
                        "summary": summary[:500],
                        "url": entry.get("url", ""),
                        "publish_date": pub_str,
                    }
                )
        except Exception:
            continue

    # Deduplicate by URL
    seen = set()
    unique: list[dict] = []
    for r in results:
        if r["url"] not in seen:
            seen.add(r["url"])
            unique.append(r)

    return {
        "query": query,
        "days": days,
        "total": len(unique),
        "articles": unique,
    }


# ---------------------------------------------------------------------------
# Tool: fetch_article
# ---------------------------------------------------------------------------
def _extract_text_trafilatura(html: str, url: str) -> tuple[str, str]:
    """Extract title + body using trafilatura (best for news articles)."""
    import trafilatura

    doc = trafilatura.extract(
        html,
        url=url,
        output_format="xml",
        include_title=True,
        include_links=False,
        include_images=False,
        include_formatting=False,
    )
    if doc:
        # trafilatura returns XML with <head> and <text>
        from xml.etree import ElementTree

        try:
            root = ElementTree.fromstring(doc)
        except ElementTree.ParseError:
            root = ElementTree.fromstring(f"<root>{doc}</root>")
        title = ""
        body = ""
        head = root.find(".//head")
        if head is not None:
            title = " ".join(head.itertext()).strip()
        text_el = root.find(".//text")
        if text_el is not None:
            body = "\n".join(
                p.text or "" for p in text_el.findall(".//p")
            ).strip()
        if not body:
            body = " ".join(root.itertext()).strip()
        return title, body
    return "", ""


def _extract_text_bs4(html: str) -> tuple[str, str]:
    """Extract title + body using BeautifulSoup (fallback)."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    title = ""
    if soup.title:
        title = soup.title.get_text(strip=True)
    # Remove script, style, nav, footer, header
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()
    # Try article/main tag first
    body_el = soup.find("article") or soup.find("main") or soup.find("body")
    if body_el:
        text = body_el.get_text(separator="\n", strip=True)
    else:
        text = soup.get_text(separator="\n", strip=True)
    # Clean up: collapse blank lines
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    return title, "\n".join(lines)


@mcp.tool()
def fetch_article(url: str) -> dict:
    """
    Fetch the full text of a news article by URL.

    Args:
        url:  Full URL of the article

    Returns:
        dict with keys: url, title, text, success
    """
    # --- Step 1: fetch HTML ---
    try:
        resp = httpx.get(
            url,
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; MiningAgent/1.0)"},
        )
        resp.raise_for_status()
        html = resp.text
    except Exception:
        html = ""

    # --- Step 2: try trafilatura ---
    title, body = "", ""
    if html:
        try:
            title, body = _extract_text_trafilatura(html, url)
        except Exception:
            pass

    # --- Step 3: fallback to BeautifulSoup ---
    if not body and html:
        try:
            title, body = _extract_text_bs4(html)
        except Exception:
            pass

    # --- Step 4: last resort — return summary from RSS feed ---
    if not body:
        for feed_url in RSS_FEEDS:
            for entry in _fetch_feed(feed_url):
                if entry.get("url") == url:
                    return {
                        "url": url,
                        "title": entry.get("title", ""),
                        "text": entry.get("summary", ""),
                        "success": True,
                    }

    return {
        "url": url,
        "title": title,
        "text": body[:5000],
        "success": bool(body),
    }


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    mcp.run(transport="sse", host="0.0.0.0", port=8001)
