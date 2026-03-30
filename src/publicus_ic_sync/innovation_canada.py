from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import html
import json
import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from playwright.async_api import (
    Browser,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from .config import Settings
from .db import ProgramDetailRecord
from .normalization import normalize_text


LOGGER = logging.getLogger(__name__)
SALESFORCE_ID_PREFIXES = ("a0", "a00", "a005", "a000", "a00O")
LIST_PAGE_SIZE = 200
DETAIL_BATCH_MULTIPLIER = 4
HTML_TAG_RE = re.compile(r"<[^>]+>")


@dataclass
class DiscoveryResult:
    story_id: str
    matched_total: int
    dov_ids: set[str] = field(default_factory=set)
    program_titles_by_dov_id: dict[str, set[str]] = field(default_factory=dict)
    action_counts: dict[str, int] = field(default_factory=dict)
    action_samples: list[dict[str, Any]] = field(default_factory=list)

    def register_title(self, dov_id: str, title: str) -> None:
        cleaned = title.strip()
        if not dov_id or not cleaned:
            return
        self.program_titles_by_dov_id.setdefault(dov_id, set()).add(cleaned)


def _looks_like_dov_id(value: str | None) -> bool:
    if not value:
        return False
    compact = value.strip()
    return len(compact) in (15, 18) and compact.startswith(SALESFORCE_ID_PREFIXES)


def _first(values: dict[str, list[str]], key: str, default: str = "") -> str:
    return values.get(key, [default])[0]


def _extract_ids_from_text(value: str) -> set[str]:
    candidates = set()
    for token in value.replace("%2C", ",").replace(";", ",").split(","):
        token = token.strip()
        if _looks_like_dov_id(token):
            candidates.add(token)
    return candidates


def _title_candidates(payload: dict[str, Any]) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            dov_id = node.get("id") or node.get("dovId")
            title = node.get("titleEN") or node.get("title") or node.get("name")
            if isinstance(dov_id, str) and isinstance(title, str) and _looks_like_dov_id(dov_id):
                candidates.append((dov_id, title))
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(payload)
    return candidates


async def _open_site_page(settings: Settings) -> tuple[Browser, Page]:
    playwright = await async_playwright().start()
    browser: Browser = await playwright.chromium.launch(headless=settings.headless)
    page = await browser.new_page()
    await page.goto(settings.site_url, wait_until="domcontentloaded")
    try:
        await page.wait_for_load_state("networkidle", timeout=5_000)
    except PlaywrightTimeoutError:
        await page.wait_for_timeout(2_000)
    page._publicus_playwright = playwright  # type: ignore[attr-defined]
    return browser, page


async def _close_site_page(browser: Browser, page: Page) -> None:
    await browser.close()
    playwright = getattr(page, "_publicus_playwright", None)
    if playwright is not None:
        await playwright.stop()


async def _browser_action_request(
    page: Page, settings: Settings, payload: dict[str, str]
) -> dict[str, Any]:
    result = await page.evaluate(
        """
        async ({ tokenEndpoint, actionEndpoint, payload }) => {
          const tokenResponse = await fetch(tokenEndpoint, {
            method: 'POST',
            credentials: 'include'
          });
          const requestToken = await tokenResponse.text();
          const params = new URLSearchParams({
            ...payload,
            requestToken,
            requestLanguage: payload.requestLanguage || payload.language,
            transactionId: payload.transactionId
          });
          const response = await fetch(actionEndpoint, {
            method: 'POST',
            credentials: 'include',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: params.toString()
          });
          return {
            ok: response.ok,
            status: response.status,
            text: await response.text()
          };
        }
        """,
        {
            "tokenEndpoint": settings.token_endpoint,
            "actionEndpoint": settings.action_endpoint,
            "payload": payload,
        },
    )
    if not result.get("ok"):
        raise RuntimeError(f"Browser action request failed: {result}")
    body = json.loads(result["text"])
    if not body.get("success"):
        raise RuntimeError(json.dumps(body, ensure_ascii=False))
    return body


async def _browser_batch_action_requests(
    page: Page,
    settings: Settings,
    payloads: list[dict[str, str]],
    *,
    concurrency: int,
) -> list[dict[str, Any]]:
    return await page.evaluate(
        """
        async ({ tokenEndpoint, actionEndpoint, payloads, concurrency }) => {
          const runPayload = async (payload) => {
            try {
              const tokenResponse = await fetch(tokenEndpoint, {
                method: 'POST',
                credentials: 'include'
              });
              const requestToken = await tokenResponse.text();
              const params = new URLSearchParams({
                ...payload,
                requestToken,
                requestLanguage: payload.requestLanguage || payload.language,
                transactionId: payload.transactionId
              });
              const response = await fetch(actionEndpoint, {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                body: params.toString()
              });
              return {
                payload,
                ok: response.ok,
                status: response.status,
                text: await response.text()
              };
            } catch (error) {
              return {
                payload,
                ok: false,
                status: 0,
                error: String(error)
              };
            }
          };

          const results = new Array(payloads.length);
          let nextIndex = 0;

          const worker = async () => {
            while (nextIndex < payloads.length) {
              const index = nextIndex++;
              results[index] = await runPayload(payloads[index]);
            }
          };

          const workerCount = Math.max(1, Math.min(concurrency, payloads.length));
          await Promise.all(Array.from({ length: workerCount }, worker));
          return results;
        }
        """,
        {
            "tokenEndpoint": settings.token_endpoint,
            "actionEndpoint": settings.action_endpoint,
            "payloads": payloads,
            "concurrency": concurrency,
        },
    )


def _html_to_plain_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    without_tags = HTML_TAG_RE.sub(" ", raw_html)
    normalized = re.sub(r"\s+", " ", html.unescape(without_tags)).strip()
    return normalized


def _to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _build_detail_record(story_id: str, body: dict[str, Any], dov_id: str) -> ProgramDetailRecord:
    data = body.get("response") or {}
    categories = data.get("categories") or {}
    how_it_works_html = data.get("howItWorks", "")
    scope_html = data.get("scopeHtml", "")
    additional_properties = data.get("additionalProperties") or {}
    return ProgramDetailRecord(
        dov_id=data.get("id", dov_id),
        story_id=story_id,
        title=data.get("title", ""),
        title_en=data.get("titleEN", data.get("title", "")),
        short_description=data.get("shortDescription", ""),
        long_description=data.get("longDescription", ""),
        organization=data.get("organization", ""),
        organization_url=data.get("organizationUrl", ""),
        program_status=data.get("programStatus", ""),
        application_status=data.get("applicationStatus", ""),
        intake=data.get("programIntake", ""),
        intake_method=data.get("programIntakeMethod", ""),
        intake_start_date=data.get("programIntakeStartDate", ""),
        program_intake_closing_date=data.get("programIntakeClosingDate", ""),
        program_close_date=data.get("programCloseDate", ""),
        repayable=data.get("repayable", ""),
        ceiling=data.get("ceiling"),
        ceiling_formatted=data.get("ceilingFormatted", ""),
        floor=data.get("floor"),
        floor_formatted=data.get("floorFormatted", ""),
        max_of_project_costs=data.get("maxOfProjectCosts"),
        max_project_months=_to_int(data.get("maxLengthOfProjectMonths")),
        program_detail_type=data.get("type", ""),
        hide_status=bool(data.get("hideStatus", False)),
        how_it_works_html=how_it_works_html,
        how_it_works_plain=_html_to_plain_text(how_it_works_html),
        scope_html=scope_html,
        scope_plain=_html_to_plain_text(scope_html),
        past_recipient_url=data.get("pastRecipientUrl", ""),
        cognit_metadata=additional_properties if isinstance(additional_properties, dict) else {},
        categories=categories,
        raw_payload=body,
    )


async def discover_dov_ids(settings: Settings) -> DiscoveryResult:
    parsed_url = urlparse(settings.site_url)
    story_id = _first(parse_qs(parsed_url.query), "token")
    discovery = DiscoveryResult(story_id=story_id, matched_total=0)
    browser, page = await _open_site_page(settings)

    try:
        starting_result = 0
        while True:
            payload = {
                "language": settings.language,
                "storyId": story_id,
                "action": "getDovsForListView",
                "requestLanguage": settings.language,
                "transactionId": str(uuid4()),
                "category": "all",
                "numberOfResults": str(LIST_PAGE_SIZE),
                "startingResult": str(starting_result),
                "scoresRequired": "false",
            }
            body = await _browser_action_request(page, settings, payload)
            discovery.action_counts["getDovsForListView"] = (
                discovery.action_counts.get("getDovsForListView", 0) + 1
            )
            if len(discovery.action_samples) < 20:
                discovery.action_samples.append(
                    {
                        "action": "getDovsForListView",
                        "payload_keys": sorted(payload.keys()),
                        "payload": payload,
                    }
                )

            response = body.get("response") or {}
            discovery.matched_total = int(response.get("totalNumberOfResults") or 0)
            dov_results = response.get("dovResults") or []
            if not dov_results:
                break

            for result in dov_results:
                dov_id = result.get("id")
                title = result.get("titleEN") or result.get("title") or ""
                if _looks_like_dov_id(dov_id):
                    discovery.dov_ids.add(dov_id)
                    discovery.register_title(dov_id, title)

            starting_result += len(dov_results)
            if discovery.matched_total and starting_result >= discovery.matched_total:
                break

        return discovery
    finally:
        await _close_site_page(browser, page)


async def fetch_all_details(
    settings: Settings,
    *,
    story_id: str,
    dov_ids: list[str],
) -> tuple[list[ProgramDetailRecord], dict[str, str]]:
    browser, page = await _open_site_page(settings)
    errors: dict[str, str] = {}
    details: list[ProgramDetailRecord] = []
    batch_size = max(settings.detail_concurrency, settings.detail_concurrency * DETAIL_BATCH_MULTIPLIER)

    try:
        for start in range(0, len(dov_ids), batch_size):
            batch = dov_ids[start : start + batch_size]
            payloads = [
                {
                    "dovId": dov_id,
                    "language": settings.language,
                    "storyId": story_id,
                    "action": "getDovDetail",
                    "requestLanguage": settings.language,
                    "transactionId": str(uuid4()),
                }
                for dov_id in batch
            ]
            results = await _browser_batch_action_requests(
                page,
                settings,
                payloads,
                concurrency=settings.detail_concurrency,
            )
            for result in results:
                dov_id = result.get("payload", {}).get("dovId", "")
                try:
                    if not result.get("ok"):
                        raise RuntimeError(result.get("error") or json.dumps(result))
                    body = json.loads(result["text"])
                    if not body.get("success"):
                        raise RuntimeError(json.dumps(body, ensure_ascii=False))
                    details.append(_build_detail_record(story_id, body, dov_id))
                except Exception as exc:
                    errors[dov_id] = str(exc)
                    LOGGER.exception("Failed to fetch detail for %s", dov_id)

        return details, errors
    finally:
        await _close_site_page(browser, page)


def best_title(detail: ProgramDetailRecord) -> str:
    return detail.title_en or detail.title


def match_score(source_title: str, candidate_title: str) -> float:
    if not source_title or not candidate_title:
        return 0.0
    if source_title == candidate_title:
        return 1.0
    return SequenceMatcher(a=source_title, b=candidate_title).ratio()


def build_title_index(details: list[ProgramDetailRecord]) -> dict[str, ProgramDetailRecord]:
    index: dict[str, ProgramDetailRecord] = {}
    for detail in details:
        for title in {best_title(detail), normalize_text(detail.title)}:
            if title and title not in index:
                index[title] = detail
    return index

