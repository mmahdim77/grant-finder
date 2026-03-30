from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
import re
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from openai import OpenAI
from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from .config import Settings
from .db import Database, utc_now


LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = "program_website_extraction_v1"
EXTRACTION_MODEL = os.getenv("OPENAI_EXTRACTION_MODEL", "gpt-4.1-mini")
CRAWL_CONCURRENCY = int(os.getenv("IC_PROGRAMS_WEBSITE_CRAWL_CONCURRENCY", "8"))
MAX_AGE_HOURS = int(os.getenv("IC_PROGRAMS_WEBSITE_MAX_AGE_HOURS", "168"))
MAX_TEXT_CHARS = int(os.getenv("IC_PROGRAMS_WEBSITE_MAX_TEXT_CHARS", "45000"))
# IC sync defaults allow very deep scrolling; website crawls should stay bounded.
WEBSITE_MAX_SCROLL_ITERATIONS = int(os.getenv("IC_PROGRAMS_WEBSITE_MAX_SCROLLS", "35"))
# Commit after this many completed URL jobs (each unique normalized URL processed once).
COMMIT_EVERY_N_URL_JOBS = max(1, int(os.getenv("IC_PROGRAMS_WEBSITE_COMMIT_EVERY_N", "10")))

TRACKING_QUERY_KEYS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
}

# WAF / anti-bot interstitials (Radware, Cloudflare, etc.) — wait for JS to finish, then detect if still stuck.
_BOT_CHALLENGE_SUBSTRINGS = (
    "radware",
    "verifying your browser",
    "verifying you are human",
    "attention required",
    "cf-browser-verification",
    "just a moment",
    "checking your browser",
    "checking if the site connection is secure",
    "turnstile",
    "hcaptcha",
    "recaptcha",
    "are you a robot",
    "enable javascript and cookies",
    "ddos protection by",
    "incapsula incident id",
)

_CHROME_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_STEALTH_INIT_SCRIPT = """
(() => {
  try {
    Object.defineProperty(navigator, "webdriver", { get: () => undefined, configurable: true });
  } catch (e) {}
  try {
    window.chrome = window.chrome || { runtime: {} };
  } catch (e) {}
})();
"""


def _url_for_navigation(raw_url: str) -> str:
    """Same host/path as the IC URL but strip marketing/analytics query params before HTTP navigation."""
    parsed = urlparse(raw_url.strip())
    filtered = [
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k.lower() not in TRACKING_QUERY_KEYS
    ]
    query = urlencode(filtered, doseq=True)
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, "", query, ""))


def _chromium_launch_args() -> list[str]:
    extra = os.getenv("IC_PROGRAMS_CHROMIUM_ARGS", "").strip()
    if extra:
        return [a.strip() for a in extra.split(",") if a.strip()]
    return [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
    ]


def _looks_like_bot_challenge_page(title: str, body_snippet: str) -> bool:
    combined = f"{title}\n{body_snippet}".lower()
    return any(marker in combined for marker in _BOT_CHALLENGE_SUBSTRINGS)


def _min_meaningful_text_chars() -> int:
    return max(120, int(os.getenv("IC_PROGRAMS_WEBSITE_MIN_TEXT_CHARS", "200")))

EXTRACTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["metadata", "program_identity", "extraction_quality"],
    "properties": {
        "metadata": {
            "type": "object",
            "additionalProperties": False,
            "required": ["source_url", "page_title", "language", "content_type"],
            "properties": {
                "source_url": {"type": "string"},
                "page_title": {"type": "string"},
                "language": {"type": "string"},
                "content_type": {"type": "string"},
            },
        },
        "program_identity": {
            "type": "object",
            "additionalProperties": False,
            "required": ["program_name", "organization_name"],
            "properties": {
                "program_name": {"type": "string"},
                "organization_name": {"type": "string"},
                "program_summary": {"type": ["string", "null"]},
                "program_category": {"type": ["string", "null"]},
            },
        },
        "eligibility": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "applicant_types": {"type": "array", "items": {"type": "string"}},
                "geographic_scope": {"type": "array", "items": {"type": "string"}},
                "required_criteria": {"type": "array", "items": {"type": "string"}},
                "ineligible_criteria": {"type": "array", "items": {"type": "string"}},
            },
        },
        "funding": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "funding_type": {"type": ["string", "null"]},
                "non_repayable": {"type": ["boolean", "null"]},
                "min_amount_cad": {"type": ["number", "null"]},
                "max_amount_cad": {"type": ["number", "null"]},
                "coverage_percent_min": {"type": ["number", "null"]},
                "coverage_percent_max": {"type": ["number", "null"]},
                "eligible_costs": {"type": "array", "items": {"type": "string"}},
                "ineligible_costs": {"type": "array", "items": {"type": "string"}},
            },
        },
        "application": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "application_status": {"type": ["string", "null"]},
                "application_url": {"type": ["string", "null"]},
                "application_methods": {"type": "array", "items": {"type": "string"}},
                "required_documents": {"type": "array", "items": {"type": "string"}},
                "process_steps": {"type": "array", "items": {"type": "string"}},
            },
        },
        "timelines": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "program_open_date": {"type": ["string", "null"]},
                "application_deadline": {"type": ["string", "null"]},
                "intake_rounds": {"type": "array", "items": {"type": "string"}},
            },
        },
        "contact": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "emails": {"type": "array", "items": {"type": "string"}},
                "phones": {"type": "array", "items": {"type": "string"}},
                "address_text": {"type": ["string", "null"]},
            },
        },
        "resources": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "downloads": {"type": "array", "items": {"type": "string"}},
                "faq_items": {"type": "array", "items": {"type": "string"}},
            },
        },
        "extraction_quality": {
            "type": "object",
            "additionalProperties": False,
            "required": ["overall_confidence", "warnings"],
            "properties": {
                "overall_confidence": {"type": "number"},
                "warnings": {"type": "array", "items": {"type": "string"}},
                "pdf_followup_needed": {"type": "boolean"},
                "manual_review_recommended": {"type": "boolean"},
            },
        },
    },
}


@dataclass(frozen=True)
class ProgramUrlRow:
    dov_id: str
    source_url: str
    title_en: str
    organization: str


@dataclass
class CrawlOutcome:
    normalized_url: str
    source_url: str
    final_url: str
    page_title: str
    page_text: str
    content_hash: str
    status: str
    error: str
    crawled_at: datetime | None


def _normalize_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    filtered_query = [
        (k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k.lower() not in TRACKING_QUERY_KEYS
    ]
    query = urlencode(filtered_query, doseq=True)
    normalized = urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", query, ""))
    return normalized


async def _open_browser(settings: Settings) -> tuple[Any, Browser]:
    playwright = await async_playwright().start()
    channel = os.getenv("IC_PROGRAMS_PLAYWRIGHT_CHANNEL", "").strip() or None
    browser = await playwright.chromium.launch(
        headless=settings.headless,
        channel=channel,
        args=_chromium_launch_args(),
    )
    return playwright, browser


async def _new_browser_context(browser: Browser) -> BrowserContext:
    ctx = await browser.new_context(
        user_agent=os.getenv("IC_PROGRAMS_USER_AGENT", _CHROME_USER_AGENT),
        locale=os.getenv("IC_PROGRAMS_LOCALE", "en-CA"),
        timezone_id=os.getenv("IC_PROGRAMS_TZ", "America/Toronto"),
        viewport={
            "width": int(os.getenv("IC_PROGRAMS_VIEWPORT_W", "1365")),
            "height": int(os.getenv("IC_PROGRAMS_VIEWPORT_H", "900")),
        },
        device_scale_factor=1,
        has_touch=False,
        is_mobile=False,
        java_script_enabled=True,
        extra_http_headers={
            "Accept-Language": os.getenv("IC_PROGRAMS_ACCEPT_LANGUAGE", "en-CA,en-US;q=0.9,en;q=0.8"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Cache-Control": "max-age=0",
        },
    )
    await ctx.add_init_script(_STEALTH_INIT_SCRIPT)
    return ctx


async def _wait_for_challenge_resolution(page: Page) -> None:
    """Give WAF JS (Radware, Cloudflare, etc.) time to complete before we scrape."""
    challenge_timeout_ms = int(os.getenv("IC_PROGRAMS_WEBSITE_CHALLENGE_WAIT_MS", "28000"))
    poll_ms = int(os.getenv("IC_PROGRAMS_WEBSITE_CHALLENGE_POLL_MS", "1800"))
    deadline = time.monotonic() + (challenge_timeout_ms / 1000.0)
    min_chars = max(80, _min_meaningful_text_chars() // 2)

    while time.monotonic() < deadline:
        title = await page.title()
        snippet = await page.evaluate(
            "() => document.body ? (document.body.innerText || '').slice(0, 8000) : ''"
        )
        snippet = snippet or ""
        if not _looks_like_bot_challenge_page(title, snippet):
            if len(snippet.strip()) >= min_chars:
                return
            if len(snippet.strip()) >= 80 and not any(
                x in title.lower() for x in ("radware", "just a moment", "cloudflare", "attention required")
            ):
                return
        await page.wait_for_timeout(poll_ms)


async def _crawl_page(page: Page, source_url: str, normalized_url: str, settings: Settings) -> CrawlOutcome:
    nav_url = _url_for_navigation(source_url)
    goto_wait = os.getenv("IC_PROGRAMS_WEBSITE_GOTO_WAIT", "domcontentloaded").strip() or "domcontentloaded"
    if goto_wait not in ("domcontentloaded", "load", "commit", "networkidle"):
        goto_wait = "domcontentloaded"
    try:
        await page.goto(nav_url, wait_until=goto_wait, timeout=settings.request_timeout_seconds * 1000)
        try:
            await page.wait_for_load_state("networkidle", timeout=10_000)
        except PlaywrightTimeoutError:
            await page.wait_for_timeout(2_000)

        await _wait_for_challenge_resolution(page)

        stable_count = 0
        last_height = 0
        max_iters = min(settings.max_scroll_iterations, WEBSITE_MAX_SCROLL_ITERATIONS)
        for _ in range(max_iters):
            current_height = await page.evaluate("() => document.body ? document.body.scrollHeight : 0")
            await page.evaluate("() => window.scrollTo(0, document.body ? document.body.scrollHeight : 0)")
            await page.wait_for_timeout(int(settings.scroll_pause_seconds * 1000))
            if int(current_height) <= int(last_height):
                stable_count += 1
            else:
                stable_count = 0
            if stable_count >= settings.stable_scroll_iterations:
                break
            last_height = int(current_height)

        raw_title = await page.title()
        text = await page.evaluate(
            """
            () => {
              const root = document.querySelector("main") || document.querySelector("article") || document.body;
              if (!root) return "";
              const copy = root.cloneNode(true);
              for (const bad of copy.querySelectorAll("script,style,noscript,svg,nav,footer,header")) {
                bad.remove();
              }
              return (copy.innerText || "").replace(/\\s+/g, " ").trim();
            }
            """
        )
        text = (text or "")[:MAX_TEXT_CHARS]
        body_sample = await page.evaluate(
            "() => document.body ? (document.body.innerText || '').slice(0, 12000) : ''"
        )
        if _looks_like_bot_challenge_page(raw_title, body_sample or "") or (
            len(text.strip()) < _min_meaningful_text_chars()
            and _looks_like_bot_challenge_page(raw_title, body_sample or text)
        ):
            return CrawlOutcome(
                normalized_url=normalized_url,
                source_url=source_url,
                final_url=page.url,
                page_title=raw_title,
                page_text=text,
                content_hash="",
                status="error",
                error=(
                    "Bot protection / challenge page (e.g. Radware or similar) blocked automated access or "
                    "returned too little content. Try IC_PROGRAMS_HEADLESS=false, "
                    "IC_PROGRAMS_PLAYWRIGHT_CHANNEL=chrome, or open the URL manually in a browser."
                ),
                crawled_at=utc_now(),
            )

        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return CrawlOutcome(
            normalized_url=normalized_url,
            source_url=source_url,
            final_url=page.url,
            page_title=raw_title,
            page_text=text,
            content_hash=content_hash,
            status="success",
            error="",
            crawled_at=utc_now(),
        )
    except Exception as exc:
        return CrawlOutcome(
            normalized_url=normalized_url,
            source_url=source_url,
            final_url=source_url,
            page_title="",
            page_text="",
            content_hash="",
            status="error",
            error=str(exc),
            crawled_at=utc_now(),
        )


def _extract_with_llm(client: OpenAI, *, program_title: str, organization: str, outcome: CrawlOutcome) -> dict[str, Any]:
    system_prompt = (
        "Extract structured program information from the rendered webpage text. "
        "Return only strict JSON that matches the given schema. "
        "Use null/empty arrays for missing data and do not hallucinate."
    )
    user_prompt = (
        f"Program title hint: {program_title}\n"
        f"Organization hint: {organization}\n"
        f"Source URL: {outcome.source_url}\n"
        f"Final URL: {outcome.final_url}\n"
        f"Page title: {outcome.page_title}\n\n"
        f"Rendered page text:\n{outcome.page_text}"
    )
    response = client.responses.create(
        model=EXTRACTION_MODEL,
        temperature=0,
        input=[
            {"role": "system", "content": [{"type": "input_text", "text": system_prompt}]},
            {"role": "user", "content": [{"type": "input_text", "text": user_prompt}]},
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "program_website_extraction",
                "strict": False,
                "schema": EXTRACTION_JSON_SCHEMA,
            }
        },
    )
    return json.loads(response.output_text)


def _is_cache_fresh(row: dict[str, Any]) -> bool:
    updated_at = row.get("updated_at")
    if not isinstance(updated_at, datetime):
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)
    return updated_at >= cutoff and row.get("crawl_status") == "success"


async def run_website_worker(
    settings: Settings,
    *,
    api_key: str,
    dov_id: str | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    database = Database(settings)
    database.initialize()
    rows = [
        ProgramUrlRow(
            dov_id=str(row["dov_id"]),
            source_url=str(row["organization_url"]).strip(),
            title_en=str(row["title_en"] or ""),
            organization=str(row["organization"] or ""),
        )
        for row in database.load_program_urls(dov_id=dov_id, limit=limit if not dov_id else None)
    ]
    if not rows:
        database.close()
        return {"programs_total": 0, "urls_total": 0, "crawled": 0, "cache_hits": 0, "errors": 0}

    grouped: dict[str, list[ProgramUrlRow]] = {}
    for row in rows:
        normalized = _normalize_url(row.source_url)
        grouped.setdefault(normalized, []).append(row)

    cache = database.load_url_extraction_cache(list(grouped.keys()), schema_version=SCHEMA_VERSION)

    client = OpenAI(api_key=api_key)
    playwright, browser = await _open_browser(settings)
    context = await _new_browser_context(browser)

    cache_hits = 0
    crawled = 0
    errors = 0

    sem = asyncio.Semaphore(max(1, CRAWL_CONCURRENCY))
    db_lock = asyncio.Lock()
    url_jobs_since_commit = 0

    def bump_and_maybe_commit() -> None:
        nonlocal url_jobs_since_commit
        url_jobs_since_commit += 1
        if url_jobs_since_commit >= COMMIT_EVERY_N_URL_JOBS:
            database.commit()
            url_jobs_since_commit = 0

    async def process_one(normalized_url: str, grouped_rows: list[ProgramUrlRow]) -> None:
        nonlocal cache_hits, crawled, errors
        cached = cache.get(normalized_url)
        if cached and _is_cache_fresh(cached):
            extracted_json = dict(cached.get("extracted_json") or {})
            async with db_lock:
                for program_row in grouped_rows:
                    database.upsert_program_website_profile(
                        dov_id=program_row.dov_id,
                        normalized_url=normalized_url,
                        source_url=program_row.source_url,
                        final_url=str(cached.get("final_url") or program_row.source_url),
                        page_title=str(cached.get("page_title") or ""),
                        content_hash=str(cached.get("content_hash") or ""),
                        schema_version=SCHEMA_VERSION,
                        model_name=str(cached.get("model_name") or EXTRACTION_MODEL),
                        extracted_json=extracted_json,
                        extraction_status="success",
                        extraction_error="",
                    )
                cache_hits += len(grouped_rows)
                bump_and_maybe_commit()
            return

        async with sem:
            page = await context.new_page()
            outcome = await _crawl_page(page, grouped_rows[0].source_url, normalized_url, settings)
            await page.close()

        if outcome.status != "success":
            async with db_lock:
                errors += len(grouped_rows)
                database.upsert_url_extraction(
                    normalized_url=normalized_url,
                    source_url=grouped_rows[0].source_url,
                    final_url=outcome.final_url,
                    page_title=outcome.page_title,
                    content_hash=outcome.content_hash,
                    schema_version=SCHEMA_VERSION,
                    model_name=EXTRACTION_MODEL,
                    extracted_json={},
                    crawl_status="error",
                    crawl_error=outcome.error,
                    crawled_at=outcome.crawled_at,
                    extracted_at=None,
                )
                for program_row in grouped_rows:
                    database.upsert_program_website_profile(
                        dov_id=program_row.dov_id,
                        normalized_url=normalized_url,
                        source_url=program_row.source_url,
                        final_url=outcome.final_url,
                        page_title=outcome.page_title,
                        content_hash=outcome.content_hash,
                        schema_version=SCHEMA_VERSION,
                        model_name=EXTRACTION_MODEL,
                        extracted_json={},
                        extraction_status="error",
                        extraction_error=outcome.error,
                    )
                bump_and_maybe_commit()
            return

        extracted_json: dict[str, Any]
        try:
            extracted_json = await asyncio.to_thread(
                _extract_with_llm,
                client,
                program_title=grouped_rows[0].title_en,
                organization=grouped_rows[0].organization,
                outcome=outcome,
            )
            async with db_lock:
                crawled += 1
                database.upsert_url_extraction(
                    normalized_url=normalized_url,
                    source_url=grouped_rows[0].source_url,
                    final_url=outcome.final_url,
                    page_title=outcome.page_title,
                    content_hash=outcome.content_hash,
                    schema_version=SCHEMA_VERSION,
                    model_name=EXTRACTION_MODEL,
                    extracted_json=extracted_json,
                    crawl_status="success",
                    crawl_error="",
                    crawled_at=outcome.crawled_at,
                    extracted_at=utc_now(),
                )
                for program_row in grouped_rows:
                    database.upsert_program_website_profile(
                        dov_id=program_row.dov_id,
                        normalized_url=normalized_url,
                        source_url=program_row.source_url,
                        final_url=outcome.final_url,
                        page_title=outcome.page_title,
                        content_hash=outcome.content_hash,
                        schema_version=SCHEMA_VERSION,
                        model_name=EXTRACTION_MODEL,
                        extracted_json=extracted_json,
                        extraction_status="success",
                        extraction_error="",
                    )
                bump_and_maybe_commit()
        except Exception as exc:
            async with db_lock:
                crawled += 1
                errors += len(grouped_rows)
                database.upsert_url_extraction(
                    normalized_url=normalized_url,
                    source_url=grouped_rows[0].source_url,
                    final_url=outcome.final_url,
                    page_title=outcome.page_title,
                    content_hash=outcome.content_hash,
                    schema_version=SCHEMA_VERSION,
                    model_name=EXTRACTION_MODEL,
                    extracted_json={},
                    crawl_status="error",
                    crawl_error=str(exc),
                    crawled_at=outcome.crawled_at,
                    extracted_at=None,
                )
                for program_row in grouped_rows:
                    database.upsert_program_website_profile(
                        dov_id=program_row.dov_id,
                        normalized_url=normalized_url,
                        source_url=program_row.source_url,
                        final_url=outcome.final_url,
                        page_title=outcome.page_title,
                        content_hash=outcome.content_hash,
                        schema_version=SCHEMA_VERSION,
                        model_name=EXTRACTION_MODEL,
                        extracted_json={},
                        extraction_status="error",
                        extraction_error=str(exc),
                    )
                bump_and_maybe_commit()
            LOGGER.exception("Website extraction failed for %s", normalized_url)

    try:
        await asyncio.gather(
            *(process_one(normalized_url, grouped_rows) for normalized_url, grouped_rows in grouped.items())
        )
    finally:
        async with db_lock:
            if url_jobs_since_commit > 0:
                database.commit()
                url_jobs_since_commit = 0
        await context.close()
        await browser.close()
        await playwright.stop()
        database.close()

    return {
        "programs_total": len(rows),
        "urls_total": len(grouped),
        "crawled": crawled,
        "cache_hits": cache_hits,
        "errors": errors,
    }

