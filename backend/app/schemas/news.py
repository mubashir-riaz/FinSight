"""Normalized company news schema, evidence IDs, and deduplication.

Stores only headline, source, URL, publication timestamp, and a short summary (linking out
to the original article). Verified against live Finnhub `/api/v1/company-news` responses
(2026-12-28): `id`, `headline`, `source`, `url`, `datetime` (Unix seconds), `summary`.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel

MAX_SUMMARY_CHARS = 500
_WHITESPACE_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


class NewsItem(BaseModel):
    """One deduplicated, evidence-citable company news article."""

    evidence_id: str
    article_id: int | None = None
    headline: str
    source: str
    url: str
    published_at: datetime
    summary: str = ""


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return _WHITESPACE_RE.sub(" ", value).strip()


def _clip_summary(text: str, max_chars: int = MAX_SUMMARY_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    clipped = text[: max_chars - 3].rsplit(" ", 1)[0].rstrip(".,;:")
    return f"{clipped}..." if clipped else f"{text[: max_chars - 3]}..."


def _normalize_headline_key(headline: str) -> str:
    return _NON_ALNUM_RE.sub(" ", headline.lower()).strip()


def make_news_evidence_id(
    article_id: int | None, url: str, headline: str, published_at: datetime
) -> str:
    """Build a stable evidence ID: `news:<id>` or `news:<12-char-hash>` when id is absent."""
    if article_id is not None and article_id > 0:
        return f"news:{article_id}"
    seed = url.strip().lower() or f"{_normalize_headline_key(headline)}|{published_at.isoformat()}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"news:{digest}"


def parse_finnhub_article(raw: dict[str, Any]) -> NewsItem | None:
    """Normalize one raw Finnhub company-news dict, or return None if unusable."""
    headline = _clean_text(raw.get("headline"))
    if not headline:
        return None

    ts = raw.get("datetime")
    if isinstance(ts, bool) or not isinstance(ts, int | float) or ts <= 0:
        return None
    published_at = datetime.fromtimestamp(float(ts), tz=UTC)

    raw_id = raw.get("id")
    article_id = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) else None
    source = _clean_text(raw.get("source")) or "Unknown"
    url = _clean_text(raw.get("url"))
    summary = _clip_summary(_clean_text(raw.get("summary")))

    evidence_id = make_news_evidence_id(article_id, url, headline, published_at)
    return NewsItem(
        evidence_id=evidence_id,
        article_id=article_id,
        headline=headline,
        source=source,
        url=url,
        published_at=published_at,
        summary=summary,
    )


def normalize_and_dedupe_news(
    raw_items: list[dict[str, Any]], *, limit: int = 20
) -> list[NewsItem]:
    """Parse, sort newest-first, deduplicate (by ID, URL, or headline), and cap at `limit`."""
    parsed = [item for row in raw_items if (item := parse_finnhub_article(row)) is not None]
    parsed.sort(key=lambda item: item.published_at, reverse=True)

    deduped: list[NewsItem] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    seen_headlines: set[str] = set()

    for item in parsed:
        if item.evidence_id in seen_ids:
            continue
        url_key = item.url.lower()
        if url_key and url_key in seen_urls:
            continue
        headline_key = _normalize_headline_key(item.headline)
        if headline_key and headline_key in seen_headlines:
            continue

        seen_ids.add(item.evidence_id)
        if url_key:
            seen_urls.add(url_key)
        if headline_key:
            seen_headlines.add(headline_key)
        deduped.append(item)

        if len(deduped) >= limit:
            break

    return deduped
