from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Iterable

from openai import OpenAI
from psycopg.types.json import Jsonb

from .db import Database


EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")
BATCH_SIZE = 64
# MVP: only embed this many historical grant rows (deterministic order by ref_number).
MAX_HISTORICAL_EMBED_ROWS = int(os.getenv("HISTORICAL_EMBED_LIMIT", "20000"))


@dataclass(frozen=True)
class EmbeddingRow:
    row_id: str
    source_table: str
    source_key: str
    text: str
    metadata: dict[str, object]


SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS public.search_embeddings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    row_id TEXT NOT NULL UNIQUE,
    source_table TEXT NOT NULL,
    source_key TEXT NOT NULL,
    embedding vector(1536) NOT NULL,
    embedding_model TEXT NOT NULL,
    search_text TEXT NOT NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS search_embeddings_ivfflat_idx
ON public.search_embeddings USING ivfflat (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS public.program_links (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    current_dov_id TEXT NOT NULL REFERENCES public.ic_programs(dov_id) ON DELETE CASCADE,
    grant_ref_number TEXT NOT NULL,
    match_method TEXT NOT NULL,
    match_confidence DOUBLE PRECISION NOT NULL,
    evidence_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (current_dov_id, grant_ref_number, match_method)
);
"""


def _vector_literal(values: list[float]) -> str:
    return "[" + ",".join(str(v) for v in values) + "]"


def ensure_embedding_schema(database: Database) -> None:
    with database.connection.cursor() as cursor:
        cursor.execute(SCHEMA_SQL)
    database.connection.commit()


def purge_grant_embeddings_outside_mvp(database: Database, limit: int) -> int:
    """
    Remove grant vectors not in the MVP slice (first `limit` rows by ref_number).
    Keeps ic_programs embeddings untouched.
    """
    with database.connection.cursor() as cursor:
        cursor.execute(
            """
            DELETE FROM public.search_embeddings se
            WHERE se.source_table = 'grants'
              AND se.source_key NOT IN (
                SELECT ref_number
                FROM public.grants_search_docs
                ORDER BY ref_number
                LIMIT %s
              )
            """,
            (limit,),
        )
        deleted = cursor.rowcount
    database.connection.commit()
    return deleted


def load_embedding_corpus(database: Database) -> list[EmbeddingRow]:
    rows: list[EmbeddingRow] = []
    with database.connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                dov_id,
                concat_ws(
                    ' ',
                    title_en,
                    short_description,
                    long_description,
                    how_it_works_plain,
                    scope_plain,
                    organization,
                    repayable
                ) AS text,
                jsonb_build_object(
                    'type', 'current_program',
                    'program_status', program_status,
                    'application_status', application_status,
                    'categories', categories_json
                ) AS meta
            FROM public.ic_programs
            """
        )
        for row in cursor.fetchall():
            rows.append(
                EmbeddingRow(
                    row_id=f"ic_programs:{row['dov_id']}",
                    source_table="ic_programs",
                    source_key=row["dov_id"],
                    text=row["text"] or "",
                    metadata=dict(row["meta"] or {}),
                )
            )

        cursor.execute(
            """
            SELECT
                ref_number,
                search_text
            FROM public.grants_search_docs
            ORDER BY ref_number
            LIMIT %s
            """
            ,
            (MAX_HISTORICAL_EMBED_ROWS,),
        )
        for row in cursor.fetchall():
            rows.append(
                EmbeddingRow(
                    row_id=f"grants:{row['ref_number']}",
                    source_table="grants",
                    source_key=row["ref_number"],
                    text=row["search_text"] or "",
                    metadata={"type": "historical_grant"},
                )
            )
    return rows


def _chunked(values: list[EmbeddingRow], size: int) -> Iterable[list[EmbeddingRow]]:
    for i in range(0, len(values), size):
        yield values[i : i + size]


def build_embeddings(database: Database, api_key: str) -> int:
    ensure_embedding_schema(database)
    purge_grant_embeddings_outside_mvp(database, MAX_HISTORICAL_EMBED_ROWS)
    corpus = [r for r in load_embedding_corpus(database) if r.text.strip()]
    client = OpenAI(api_key=api_key)

    upserted = 0
    with database.connection.cursor() as cursor:
        for chunk in _chunked(corpus, BATCH_SIZE):
            response = client.embeddings.create(
                model=EMBEDDING_MODEL,
                input=[row.text for row in chunk],
            )
            for row, embedding in zip(chunk, response.data):
                vector = _vector_literal(list(embedding.embedding))
                cursor.execute(
                    """
                    INSERT INTO public.search_embeddings (
                        row_id, source_table, source_key, embedding, embedding_model, search_text, metadata_json, updated_at
                    ) VALUES (%s, %s, %s, %s::vector, %s, %s, %s, now())
                    ON CONFLICT (row_id) DO UPDATE
                    SET
                        embedding = excluded.embedding,
                        embedding_model = excluded.embedding_model,
                        search_text = excluded.search_text,
                        metadata_json = excluded.metadata_json,
                        updated_at = now()
                    """,
                    (
                        row.row_id,
                        row.source_table,
                        row.source_key,
                        vector,
                        EMBEDDING_MODEL,
                        row.text,
                        Jsonb(row.metadata),
                    ),
                )
                upserted += 1
    database.connection.commit()
    return upserted


def build_program_links(database: Database) -> int:
    with database.connection.cursor() as cursor:
        cursor.execute("TRUNCATE TABLE public.program_links")
        cursor.execute(
            """
            INSERT INTO public.program_links (
                current_dov_id,
                grant_ref_number,
                match_method,
                match_confidence,
                evidence_json
            )
            SELECT
                p.source_key AS current_dov_id,
                g.source_key AS grant_ref_number,
                'embedding_cosine' AS match_method,
                1 - (p.embedding <=> g.embedding) AS match_confidence,
                jsonb_build_object(
                    'program_title', ip.title_en,
                    'grant_program_name', gc.prog_name_en
                ) AS evidence_json
            FROM public.search_embeddings p
            JOIN LATERAL (
                SELECT g2.source_key, g2.embedding
                FROM public.search_embeddings g2
                WHERE g2.source_table = 'grants'
                ORDER BY p.embedding <=> g2.embedding
                LIMIT 5
            ) g ON TRUE
            JOIN public.ic_programs ip ON ip.dov_id = p.source_key
            JOIN public.grants_clean gc ON gc.ref_number = g.source_key
            WHERE p.source_table = 'ic_programs'
            """
        )
        inserted = cursor.rowcount
    database.connection.commit()
    return inserted

