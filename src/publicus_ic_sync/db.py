from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .config import Settings
from .dataset import SourceProgram


SOURCE_PROGRAMS_TABLE = "public.ic_source_programs"
PROGRAMS_TABLE = "public.ic_programs"
SOURCE_PROGRAM_MATCHES_TABLE = "public.ic_source_program_matches"
SYNC_RUNS_TABLE = "public.ic_sync_runs"
PROGRAM_SNAPSHOTS_TABLE = "public.ic_program_snapshots"
PROGRAM_URL_EXTRACT_TABLE = "public.ic_program_url_extractions"
PROGRAM_WEBSITE_PROFILE_TABLE = "public.ic_program_website_profiles"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def json_dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@dataclass(frozen=True)
class ProgramDetailRecord:
    dov_id: str
    story_id: str
    title: str
    title_en: str
    short_description: str
    long_description: str
    organization: str
    organization_url: str
    program_status: str
    application_status: str
    intake: str
    intake_method: str
    intake_start_date: str
    repayable: str
    ceiling: float | None
    ceiling_formatted: str
    max_of_project_costs: float | None
    categories: dict[str, object]
    program_detail_type: str
    hide_status: bool
    floor: float | None
    floor_formatted: str
    max_project_months: int | None
    program_intake_closing_date: str
    program_close_date: str
    how_it_works_html: str
    how_it_works_plain: str
    scope_html: str
    scope_plain: str
    past_recipient_url: str
    cognit_metadata: dict[str, Any]
    raw_payload: dict[str, object]

    @property
    def payload_hash(self) -> str:
        return hashlib.sha256(json_dumps(self.raw_payload).encode("utf-8")).hexdigest()


SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS {SOURCE_PROGRAMS_TABLE} (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_key TEXT NOT NULL UNIQUE,
    title_en TEXT NOT NULL,
    title_fr TEXT NOT NULL DEFAULT '',
    short_description_en TEXT NOT NULL DEFAULT '',
    short_description_fr TEXT NOT NULL DEFAULT '',
    long_description_en TEXT NOT NULL DEFAULT '',
    long_description_fr TEXT NOT NULL DEFAULT '',
    organization_en TEXT NOT NULL DEFAULT '',
    organization_fr TEXT NOT NULL DEFAULT '',
    organization_url_en TEXT NOT NULL DEFAULT '',
    organization_url_fr TEXT NOT NULL DEFAULT '',
    normalized_title_en TEXT NOT NULL,
    normalized_title_fr TEXT NOT NULL,
    last_imported_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS {PROGRAMS_TABLE} (
    dov_id TEXT PRIMARY KEY,
    story_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    title_en TEXT NOT NULL DEFAULT '',
    short_description TEXT NOT NULL DEFAULT '',
    long_description TEXT NOT NULL DEFAULT '',
    organization TEXT NOT NULL DEFAULT '',
    organization_url TEXT NOT NULL DEFAULT '',
    program_status TEXT NOT NULL DEFAULT '',
    application_status TEXT NOT NULL DEFAULT '',
    intake TEXT NOT NULL DEFAULT '',
    intake_method TEXT NOT NULL DEFAULT '',
    intake_start_date TEXT NOT NULL DEFAULT '',
    intake_close_date TEXT NOT NULL DEFAULT '',
    program_close_date TEXT NOT NULL DEFAULT '',
    repayable TEXT NOT NULL DEFAULT '',
    ceiling DOUBLE PRECISION,
    ceiling_formatted TEXT NOT NULL DEFAULT '',
    floor DOUBLE PRECISION,
    floor_formatted TEXT NOT NULL DEFAULT '',
    max_of_project_costs DOUBLE PRECISION,
    max_project_months INTEGER,
    program_detail_type TEXT NOT NULL DEFAULT '',
    hide_status BOOLEAN NOT NULL DEFAULT FALSE,
    how_it_works_html TEXT NOT NULL DEFAULT '',
    how_it_works_plain TEXT NOT NULL DEFAULT '',
    scope_html TEXT NOT NULL DEFAULT '',
    scope_plain TEXT NOT NULL DEFAULT '',
    past_recipient_url TEXT NOT NULL DEFAULT '',
    cognit_metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
    categories_json JSONB NOT NULL,
    raw_payload_json JSONB NOT NULL,
    payload_hash TEXT NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    last_synced_at TIMESTAMPTZ NOT NULL
);

ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS intake_close_date TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS program_close_date TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS floor DOUBLE PRECISION;
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS floor_formatted TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS max_project_months INTEGER;
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS program_detail_type TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS hide_status BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS how_it_works_html TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS how_it_works_plain TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS scope_html TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS scope_plain TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS past_recipient_url TEXT NOT NULL DEFAULT '';
ALTER TABLE {PROGRAMS_TABLE} ADD COLUMN IF NOT EXISTS cognit_metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb;

CREATE TABLE IF NOT EXISTS {SOURCE_PROGRAM_MATCHES_TABLE} (
    source_program_id BIGINT PRIMARY KEY REFERENCES {SOURCE_PROGRAMS_TABLE}(id) ON DELETE CASCADE,
    dov_id TEXT REFERENCES {PROGRAMS_TABLE}(dov_id) ON DELETE SET NULL,
    matched_title TEXT NOT NULL DEFAULT '',
    match_method TEXT NOT NULL,
    match_confidence DOUBLE PRECISION NOT NULL,
    last_matched_at TIMESTAMPTZ NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS {SYNC_RUNS_TABLE} (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    discovered_dov_count INTEGER NOT NULL DEFAULT 0,
    matched_count INTEGER NOT NULL DEFAULT 0,
    detail_success_count INTEGER NOT NULL DEFAULT 0,
    detail_error_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS {PROGRAM_SNAPSHOTS_TABLE} (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES {SYNC_RUNS_TABLE}(id) ON DELETE CASCADE,
    dov_id TEXT NOT NULL REFERENCES {PROGRAMS_TABLE}(dov_id) ON DELETE CASCADE,
    application_status TEXT NOT NULL DEFAULT '',
    program_status TEXT NOT NULL DEFAULT '',
    payload_hash TEXT NOT NULL,
    raw_payload_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (run_id, dov_id)
);

CREATE INDEX IF NOT EXISTS ic_source_programs_title_en_idx
ON {SOURCE_PROGRAMS_TABLE} (normalized_title_en);

CREATE INDEX IF NOT EXISTS ic_source_programs_title_fr_idx
ON {SOURCE_PROGRAMS_TABLE} (normalized_title_fr);

CREATE INDEX IF NOT EXISTS ic_programs_application_status_idx
ON {PROGRAMS_TABLE} (application_status);

CREATE INDEX IF NOT EXISTS ic_programs_status_idx
ON {PROGRAMS_TABLE} (program_status, application_status);

CREATE TABLE IF NOT EXISTS {PROGRAM_URL_EXTRACT_TABLE} (
    normalized_url TEXT PRIMARY KEY,
    source_url TEXT NOT NULL DEFAULT '',
    final_url TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    schema_version TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    extracted_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
    crawl_status TEXT NOT NULL DEFAULT 'pending',
    crawl_error TEXT NOT NULL DEFAULT '',
    crawled_at TIMESTAMPTZ,
    extracted_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {PROGRAM_WEBSITE_PROFILE_TABLE} (
    dov_id TEXT PRIMARY KEY REFERENCES {PROGRAMS_TABLE}(dov_id) ON DELETE CASCADE,
    normalized_url TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    final_url TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    content_hash TEXT NOT NULL DEFAULT '',
    schema_version TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    extracted_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
    extraction_status TEXT NOT NULL DEFAULT 'pending',
    extraction_error TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ic_program_profiles_status_idx
ON {PROGRAM_WEBSITE_PROFILE_TABLE} (extraction_status, updated_at DESC);
"""


class Database:
    def __init__(self, settings: Settings) -> None:
        self.connection = psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_database,
            user=settings.postgres_user,
            password=settings.postgres_password,
            row_factory=dict_row,
        )

    def close(self) -> None:
        self.connection.close()

    def initialize(self) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(SCHEMA_SQL)
        self.connection.commit()

    def create_run(self) -> int:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO {SYNC_RUNS_TABLE} (started_at, status) VALUES (%s, %s) RETURNING id",
                (utc_now(), "running"),
            )
            run_id = cursor.fetchone()["id"]
        self.connection.commit()
        return int(run_id)

    def finish_run(
        self,
        run_id: int,
        *,
        status: str,
        discovered_dov_count: int,
        matched_count: int,
        detail_success_count: int,
        detail_error_count: int,
        notes: str = "",
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE {SYNC_RUNS_TABLE}
                SET finished_at = %s, status = %s, discovered_dov_count = %s, matched_count = %s,
                    detail_success_count = %s, detail_error_count = %s, notes = %s
                WHERE id = %s
                """,
                (
                    utc_now(),
                    status,
                    discovered_dov_count,
                    matched_count,
                    detail_success_count,
                    detail_error_count,
                    notes,
                    run_id,
                ),
            )
        self.connection.commit()

    def upsert_source_programs(self, programs: Iterable[SourceProgram]) -> None:
        imported_at = utc_now()
        rows = [
            (
                program.source_key,
                program.title_en,
                program.title_fr,
                program.short_description_en,
                program.short_description_fr,
                program.long_description_en,
                program.long_description_fr,
                program.organization_en,
                program.organization_fr,
                program.organization_url_en,
                program.organization_url_fr,
                program.normalized_title_en,
                program.normalized_title_fr,
                imported_at,
            )
            for program in programs
        ]
        with self.connection.cursor() as cursor:
            cursor.executemany(
                f"""
                INSERT INTO {SOURCE_PROGRAMS_TABLE} (
                    source_key, title_en, title_fr, short_description_en, short_description_fr,
                    long_description_en, long_description_fr, organization_en, organization_fr,
                    organization_url_en, organization_url_fr, normalized_title_en,
                    normalized_title_fr, last_imported_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (source_key) DO UPDATE SET
                    title_en = excluded.title_en,
                    title_fr = excluded.title_fr,
                    short_description_en = excluded.short_description_en,
                    short_description_fr = excluded.short_description_fr,
                    long_description_en = excluded.long_description_en,
                    long_description_fr = excluded.long_description_fr,
                    organization_en = excluded.organization_en,
                    organization_fr = excluded.organization_fr,
                    organization_url_en = excluded.organization_url_en,
                    organization_url_fr = excluded.organization_url_fr,
                    normalized_title_en = excluded.normalized_title_en,
                    normalized_title_fr = excluded.normalized_title_fr,
                    last_imported_at = excluded.last_imported_at
                """,
                rows,
            )
        self.connection.commit()

    def load_source_program_rows(self) -> list[dict]:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"SELECT * FROM {SOURCE_PROGRAMS_TABLE} ORDER BY title_en ASC"
            )
            return list(cursor.fetchall())

    def upsert_program_detail(self, detail: ProgramDetailRecord) -> None:
        now = utc_now()
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {PROGRAMS_TABLE} (
                    dov_id, story_id, title, title_en, short_description, long_description,
                    organization, organization_url, program_status, application_status,
                    intake, intake_method, intake_start_date, intake_close_date, program_close_date,
                    repayable, ceiling, ceiling_formatted, floor, floor_formatted,
                    max_of_project_costs, max_project_months, program_detail_type, hide_status,
                    how_it_works_html, how_it_works_plain, scope_html, scope_plain,
                    past_recipient_url, cognit_metadata_json, categories_json, raw_payload_json,
                    payload_hash, first_seen_at, last_seen_at, last_synced_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (dov_id) DO UPDATE SET
                    story_id = excluded.story_id,
                    title = excluded.title,
                    title_en = excluded.title_en,
                    short_description = excluded.short_description,
                    long_description = excluded.long_description,
                    organization = excluded.organization,
                    organization_url = excluded.organization_url,
                    program_status = excluded.program_status,
                    application_status = excluded.application_status,
                    intake = excluded.intake,
                    intake_method = excluded.intake_method,
                    intake_start_date = excluded.intake_start_date,
                    intake_close_date = excluded.intake_close_date,
                    program_close_date = excluded.program_close_date,
                    repayable = excluded.repayable,
                    ceiling = excluded.ceiling,
                    ceiling_formatted = excluded.ceiling_formatted,
                    floor = excluded.floor,
                    floor_formatted = excluded.floor_formatted,
                    max_of_project_costs = excluded.max_of_project_costs,
                    max_project_months = excluded.max_project_months,
                    program_detail_type = excluded.program_detail_type,
                    hide_status = excluded.hide_status,
                    how_it_works_html = excluded.how_it_works_html,
                    how_it_works_plain = excluded.how_it_works_plain,
                    scope_html = excluded.scope_html,
                    scope_plain = excluded.scope_plain,
                    past_recipient_url = excluded.past_recipient_url,
                    cognit_metadata_json = excluded.cognit_metadata_json,
                    categories_json = excluded.categories_json,
                    raw_payload_json = excluded.raw_payload_json,
                    payload_hash = excluded.payload_hash,
                    last_seen_at = excluded.last_seen_at,
                    last_synced_at = excluded.last_synced_at
                """,
                (
                    detail.dov_id,
                    detail.story_id,
                    detail.title,
                    detail.title_en,
                    detail.short_description,
                    detail.long_description,
                    detail.organization,
                    detail.organization_url,
                    detail.program_status,
                    detail.application_status,
                    detail.intake,
                    detail.intake_method,
                    detail.intake_start_date,
                    detail.program_intake_closing_date,
                    detail.program_close_date,
                    detail.repayable,
                    detail.ceiling,
                    detail.ceiling_formatted,
                    detail.floor,
                    detail.floor_formatted,
                    detail.max_of_project_costs,
                    detail.max_project_months,
                    detail.program_detail_type,
                    detail.hide_status,
                    detail.how_it_works_html,
                    detail.how_it_works_plain,
                    detail.scope_html,
                    detail.scope_plain,
                    detail.past_recipient_url,
                    Jsonb(detail.cognit_metadata),
                    Jsonb(detail.categories),
                    Jsonb(detail.raw_payload),
                    detail.payload_hash,
                    now,
                    now,
                    now,
                ),
            )

    def insert_program_snapshot(self, run_id: int, detail: ProgramDetailRecord) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {PROGRAM_SNAPSHOTS_TABLE} (
                    run_id, dov_id, application_status, program_status, payload_hash,
                    raw_payload_json, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id, dov_id) DO UPDATE SET
                    application_status = excluded.application_status,
                    program_status = excluded.program_status,
                    payload_hash = excluded.payload_hash,
                    raw_payload_json = excluded.raw_payload_json,
                    created_at = excluded.created_at
                """,
                (
                    run_id,
                    detail.dov_id,
                    detail.application_status,
                    detail.program_status,
                    detail.payload_hash,
                    Jsonb(detail.raw_payload),
                    utc_now(),
                ),
            )

    def upsert_match(
        self,
        *,
        source_program_id: int,
        dov_id: str | None,
        matched_title: str,
        match_method: str,
        match_confidence: float,
        notes: str = "",
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {SOURCE_PROGRAM_MATCHES_TABLE} (
                    source_program_id, dov_id, matched_title, match_method, match_confidence,
                    last_matched_at, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (source_program_id) DO UPDATE SET
                    dov_id = excluded.dov_id,
                    matched_title = excluded.matched_title,
                    match_method = excluded.match_method,
                    match_confidence = excluded.match_confidence,
                    last_matched_at = excluded.last_matched_at,
                    notes = excluded.notes
                """,
                (
                    source_program_id,
                    dov_id,
                    matched_title,
                    match_method,
                    match_confidence,
                    utc_now(),
                    notes,
                ),
            )

    def commit(self) -> None:
        self.connection.commit()

    def load_program_urls(
        self, dov_id: str | None = None, *, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Programs with a crawlable URL that do not yet have a successful website profile.

        Skips rows where ``ic_program_website_profiles`` is ``extraction_status = 'success'``
        and ``extracted_json`` contains a ``program_identity`` object (same bar as the web UI).
        Failed or incomplete profiles are still selected so they can be retried.
        """
        not_yet_extracted = """
          NOT (
            COALESCE(wp.extraction_status, '') = 'success'
            AND wp.extracted_json ? 'program_identity'
            AND jsonb_typeof(wp.extracted_json->'program_identity') = 'object'
          )
        """
        with self.connection.cursor() as cursor:
            if dov_id:
                cursor.execute(
                    f"""
                    SELECT
                        p.dov_id,
                        p.title_en,
                        p.organization,
                        p.organization_url
                    FROM {PROGRAMS_TABLE} p
                    LEFT JOIN {PROGRAM_WEBSITE_PROFILE_TABLE} wp ON wp.dov_id = p.dov_id
                    WHERE p.dov_id = %s
                      AND p.organization_url <> ''
                      AND p.organization_url LIKE 'http%%'
                      AND {not_yet_extracted}
                    ORDER BY p.dov_id
                    """,
                    (dov_id,),
                )
            elif limit is not None and limit > 0:
                cursor.execute(
                    f"""
                    SELECT
                        p.dov_id,
                        p.title_en,
                        p.organization,
                        p.organization_url
                    FROM {PROGRAMS_TABLE} p
                    LEFT JOIN {PROGRAM_WEBSITE_PROFILE_TABLE} wp ON wp.dov_id = p.dov_id
                    WHERE p.organization_url <> ''
                      AND p.organization_url LIKE 'http%%'
                      AND {not_yet_extracted}
                    ORDER BY p.dov_id
                    LIMIT %s
                    """,
                    (limit,),
                )
            else:
                cursor.execute(
                    f"""
                    SELECT
                        p.dov_id,
                        p.title_en,
                        p.organization,
                        p.organization_url
                    FROM {PROGRAMS_TABLE} p
                    LEFT JOIN {PROGRAM_WEBSITE_PROFILE_TABLE} wp ON wp.dov_id = p.dov_id
                    WHERE p.organization_url <> ''
                      AND p.organization_url LIKE 'http%%'
                      AND {not_yet_extracted}
                    ORDER BY p.dov_id
                    """
                )
            return list(cursor.fetchall())

    def load_url_extraction_cache(
        self, normalized_urls: list[str], *, schema_version: str
    ) -> dict[str, dict[str, Any]]:
        if not normalized_urls:
            return {}
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT *
                FROM {PROGRAM_URL_EXTRACT_TABLE}
                WHERE normalized_url = ANY(%s)
                  AND schema_version = %s
                """,
                (normalized_urls, schema_version),
            )
            rows = list(cursor.fetchall())
        return {str(row["normalized_url"]): row for row in rows}

    def upsert_url_extraction(
        self,
        *,
        normalized_url: str,
        source_url: str,
        final_url: str,
        page_title: str,
        content_hash: str,
        schema_version: str,
        model_name: str,
        extracted_json: dict[str, Any],
        crawl_status: str,
        crawl_error: str,
        crawled_at: datetime | None,
        extracted_at: datetime | None,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {PROGRAM_URL_EXTRACT_TABLE} (
                    normalized_url, source_url, final_url, page_title, content_hash,
                    schema_version, model_name, extracted_json, crawl_status, crawl_error,
                    crawled_at, extracted_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (normalized_url) DO UPDATE SET
                    source_url = excluded.source_url,
                    final_url = excluded.final_url,
                    page_title = excluded.page_title,
                    content_hash = excluded.content_hash,
                    schema_version = excluded.schema_version,
                    model_name = excluded.model_name,
                    extracted_json = excluded.extracted_json,
                    crawl_status = excluded.crawl_status,
                    crawl_error = excluded.crawl_error,
                    crawled_at = excluded.crawled_at,
                    extracted_at = excluded.extracted_at,
                    updated_at = now()
                """,
                (
                    normalized_url,
                    source_url,
                    final_url,
                    page_title,
                    content_hash,
                    schema_version,
                    model_name,
                    Jsonb(extracted_json),
                    crawl_status,
                    crawl_error,
                    crawled_at,
                    extracted_at,
                ),
            )

    def upsert_program_website_profile(
        self,
        *,
        dov_id: str,
        normalized_url: str,
        source_url: str,
        final_url: str,
        page_title: str,
        content_hash: str,
        schema_version: str,
        model_name: str,
        extracted_json: dict[str, Any],
        extraction_status: str,
        extraction_error: str,
    ) -> None:
        with self.connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {PROGRAM_WEBSITE_PROFILE_TABLE} (
                    dov_id, normalized_url, source_url, final_url, page_title, content_hash,
                    schema_version, model_name, extracted_json, extraction_status,
                    extraction_error, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (dov_id) DO UPDATE SET
                    normalized_url = excluded.normalized_url,
                    source_url = excluded.source_url,
                    final_url = excluded.final_url,
                    page_title = excluded.page_title,
                    content_hash = excluded.content_hash,
                    schema_version = excluded.schema_version,
                    model_name = excluded.model_name,
                    extracted_json = excluded.extracted_json,
                    extraction_status = excluded.extraction_status,
                    extraction_error = excluded.extraction_error,
                    updated_at = now()
                """,
                (
                    dov_id,
                    normalized_url,
                    source_url,
                    final_url,
                    page_title,
                    content_hash,
                    schema_version,
                    model_name,
                    Jsonb(extracted_json),
                    extraction_status,
                    extraction_error,
                ),
            )

