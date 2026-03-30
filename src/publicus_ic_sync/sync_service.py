from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
from pathlib import Path

from .config import Settings
from .dataset import load_source_programs
from .db import Database
from .innovation_canada import (
    best_title,
    build_title_index,
    discover_dov_ids,
    fetch_all_details,
    match_score,
)
from .normalization import normalize_text


LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncSummary:
    run_id: int
    discovered_dov_count: int
    matched_count: int
    detail_success_count: int
    detail_error_count: int
    notes: str


def _ensure_directories(settings: Settings) -> None:
    settings.state_dir.mkdir(parents=True, exist_ok=True)
    settings.logs_dir.mkdir(parents=True, exist_ok=True)


def _match_and_store(database: Database, source_rows, details) -> int:
    details_by_exact = build_title_index(details)
    matched = 0

    for source_row in source_rows:
        source_title_en = source_row["normalized_title_en"]
        source_title_fr = source_row["normalized_title_fr"]
        exact = (
            details_by_exact.get(source_title_en)
            or details_by_exact.get(source_title_fr)
            or details_by_exact.get(source_row["title_en"])
            or details_by_exact.get(source_row["title_fr"])
        )
        if exact:
            database.upsert_match(
                source_program_id=source_row["id"],
                dov_id=exact.dov_id,
                matched_title=best_title(exact),
                match_method="normalized_exact",
                match_confidence=1.0,
            )
            matched += 1
            continue

        best_detail = None
        best_confidence = 0.0
        for detail in details:
            candidate_title = normalize_text(best_title(detail))
            confidence = max(
                match_score(source_title_en, candidate_title),
                match_score(source_title_fr, candidate_title),
            )
            if confidence > best_confidence:
                best_detail = detail
                best_confidence = confidence

        if best_detail and best_confidence >= 0.92:
            database.upsert_match(
                source_program_id=source_row["id"],
                dov_id=best_detail.dov_id,
                matched_title=best_title(best_detail),
                match_method="title_similarity",
                match_confidence=best_confidence,
                notes="Auto-matched with high normalized similarity.",
            )
            matched += 1
        else:
            database.upsert_match(
                source_program_id=source_row["id"],
                dov_id=None,
                matched_title="",
                match_method="unmatched",
                match_confidence=0.0,
                notes="No live program could be matched during this run.",
            )

    return matched


def run_sync(settings: Settings) -> SyncSummary:
    _ensure_directories(settings)
    database = Database(settings)
    database.initialize()
    run_id = database.create_run()
    notes: dict[str, object] = {}

    try:
        source_programs = load_source_programs(settings.dataset_path)
        database.upsert_source_programs(source_programs)
        source_rows = database.load_source_program_rows()

        discovery = asyncio.run(discover_dov_ids(settings))
        notes["discovery_actions"] = discovery.action_counts
        notes["matched_total"] = discovery.matched_total
        notes["discovered_program_titles"] = sum(
            len(values) for values in discovery.program_titles_by_dov_id.values()
        )

        details, errors = asyncio.run(
            fetch_all_details(
                settings,
                story_id=discovery.story_id,
                dov_ids=sorted(discovery.dov_ids),
            )
        )

        for detail in details:
            database.upsert_program_detail(detail)
            database.insert_program_snapshot(run_id, detail)

        matched_count = _match_and_store(database, source_rows, details)
        database.commit()

        notes["action_samples"] = discovery.action_samples
        if errors:
            notes["detail_errors"] = errors

        summary = SyncSummary(
            run_id=run_id,
            discovered_dov_count=len(discovery.dov_ids),
            matched_count=matched_count,
            detail_success_count=len(details),
            detail_error_count=len(errors),
            notes=json.dumps(notes, ensure_ascii=False, sort_keys=True),
        )
        database.finish_run(
            run_id,
            status="success" if not errors else "partial_success",
            discovered_dov_count=summary.discovered_dov_count,
            matched_count=summary.matched_count,
            detail_success_count=summary.detail_success_count,
            detail_error_count=summary.detail_error_count,
            notes=summary.notes,
        )
        return summary
    except Exception as exc:
        LOGGER.exception("Sync failed")
        failure_notes = json.dumps({"error": str(exc)}, ensure_ascii=False)
        database.finish_run(
            run_id,
            status="failed",
            discovered_dov_count=0,
            matched_count=0,
            detail_success_count=0,
            detail_error_count=0,
            notes=failure_notes,
        )
        raise
    finally:
        database.close()

