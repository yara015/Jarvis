"""Geopolitical insights via NewsAPI (structured for LLM summarization)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from app.core.config import settings

logger = logging.getLogger(__name__)

# Broad default query when topic and region are omitted: current global affairs signal
DEFAULT_NEWS_QUERY = (
    "(geopolitics OR international relations OR diplomacy OR "
    "global security OR United Nations OR foreign policy)"
)
MAX_CONTENT_CHARS = 800
MAX_ARTICLES = 15


def _build_newsapi_query(topic: str | None, region: str | None) -> str:
    t = (topic or "").strip()
    r = (region or "").strip()
    if t and r:
        return f"({t}) AND ({r})"
    if t:
        return t
    if r:
        return f"({r}) AND (politics OR government OR international)"
    return DEFAULT_NEWS_QUERY


def _truncate(text: str | None, max_len: int) -> str:
    if not text:
        return ""
    text = " ".join(text.split())
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def fetch_geopolitics_newsapi(
    topic: str | None = None,
    region: str | None = None,
    page_size: int = MAX_ARTICLES,
) -> dict[str, Any]:
    """
    Fetch recent English articles from NewsAPI /v2/everything.
    Returns a rich structure for downstream LLM summarization.
    """
    api_key = (settings.news_api_key or "").strip()
    if not api_key:
        logger.warning("geopolitics | NEWS_API_KEY missing")
        return {
            "data_source": "newsapi",
            "ok": False,
            "error": "NEWS_API_KEY is not configured",
            "query_used": None,
            "articles": [],
            "meta": {},
        }

    q = _build_newsapi_query(topic, region)
    now = datetime.now(timezone.utc)
    from_dt = now - timedelta(days=3)
    from_str = from_dt.strftime("%Y-%m-%d")

    base = settings.news_api_base_url.rstrip("/")
    url = f"{base}/everything"
    params = {
        "apiKey": api_key,
        "q": q,
        "language": "en",
        "sortBy": "publishedAt",
        "from": from_str,
        "pageSize": min(page_size, 100),
        "page": 1,
    }

    logger.info("geopolitics_newsapi | q=%s from=%s", q, from_str)
    try:
        response = requests.get(url, params=params, timeout=25)
        payload = response.json()
    except requests.RequestException as e:
        logger.exception("geopolitics_newsapi_request_failed: %s", e)
        return {
            "data_source": "newsapi",
            "ok": False,
            "error": str(e),
            "query_used": q,
            "articles": [],
            "meta": {"topic": topic, "region": region},
        }

    if payload.get("status") != "ok":
        err = payload.get("message") or payload.get("code") or "NewsAPI error"
        logger.warning("geopolitics_newsapi_api_error: %s", err)
        return {
            "data_source": "newsapi",
            "ok": False,
            "error": str(err),
            "query_used": q,
            "articles": [],
            "meta": {"topic": topic, "region": region, "raw": payload},
        }

    raw_articles = payload.get("articles") or []
    articles: list[dict[str, Any]] = []
    for a in raw_articles:
        src = a.get("source") or {}
        source_name = src.get("name") if isinstance(src, dict) else str(src)
        articles.append(
            {
                "title": a.get("title") or "",
                "description": _truncate(a.get("description"), 500),
                "content": _truncate(a.get("content"), MAX_CONTENT_CHARS),
                "url": a.get("url") or "",
                "source_name": source_name or "",
                "author": a.get("author") or "",
                "published_at": a.get("publishedAt") or "",
            }
        )

    return {
        "data_source": "newsapi",
        "ok": True,
        "error": None,
        "query_used": q,
        "topic_input": topic,
        "region_input": region,
        "total_results": payload.get("totalResults"),
        "article_count": len(articles),
        "articles": articles,
        "meta": {
            "fetched_at": now.isoformat(),
            "from": from_str,
            "sort_by": "publishedAt",
        },
    }


def geopolitics_insights(
    topic: str | None = None,
    region: str | None = None,
) -> dict[str, Any]:
    """Public entry: structured geopolitical context from NewsAPI (may be ok=False)."""
    return fetch_geopolitics_newsapi(topic=topic, region=region)
