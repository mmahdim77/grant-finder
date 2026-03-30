from __future__ import annotations

from .db import Database


SERVING_SQL = """
CREATE OR REPLACE VIEW public.grants_latest AS
WITH ranked AS (
    SELECT
        g.*,
        row_number() OVER (
            PARTITION BY g.ref_number
            ORDER BY g.amendment_number DESC, g.amendment_date DESC NULLS LAST
        ) AS rn
    FROM public.grants g
)
SELECT *
FROM ranked
WHERE rn = 1;

CREATE OR REPLACE VIEW public.grants_clean AS
SELECT
    ref_number,
    amendment_number,
    amendment_date,
    CASE
        WHEN upper(trim(agreement_type)) IN ('C', 'CONTRIBUTION') THEN 'contribution'
        WHEN upper(trim(agreement_type)) IN ('G', 'GRANT') THEN 'grant'
        WHEN upper(trim(agreement_type)) = 'O' THEN 'other'
        ELSE 'other'
    END AS agreement_type_norm,
    CASE
        WHEN upper(trim(coalesce(recipient_type, ''))) IN ('A','F','G','I','N','O','P','S')
            THEN upper(trim(recipient_type))
        ELSE NULL
    END AS recipient_type_norm,
    recipient_legal_name,
    recipient_operating_name,
    recipient_country,
    recipient_province,
    recipient_city,
    owner_org,
    owner_org_title,
    prog_name_en,
    agreement_title_en,
    description_en,
    expected_results_en,
    naics_identifier,
    agreement_value,
    agreement_start_date,
    agreement_end_date,
    (agreement_value < 0) AS is_negative_value,
    (agreement_start_date < DATE '2000-01-01') AS is_suspicious_old_date,
    (agreement_start_date > CURRENT_DATE) AS is_future_date
FROM public.grants_latest;

CREATE MATERIALIZED VIEW public.grants_search_docs AS
SELECT
    ref_number,
    concat_ws(
        ' ',
        coalesce(prog_name_en, ''),
        coalesce(agreement_title_en, ''),
        coalesce(description_en, ''),
        coalesce(expected_results_en, ''),
        coalesce(recipient_type_norm, ''),
        coalesce(recipient_province, ''),
        coalesce(agreement_type_norm, ''),
        coalesce(owner_org_title, '')
    ) AS search_text
FROM public.grants_clean;

CREATE UNIQUE INDEX IF NOT EXISTS grants_search_docs_ref_number_idx
ON public.grants_search_docs (ref_number);
"""


def rebuild_serving_layer(database: Database) -> None:
    with database.connection.cursor() as cursor:
        try:
            cursor.execute("DROP MATERIALIZED VIEW IF EXISTS public.grants_search_docs")
        except Exception:
            database.connection.rollback()
            with database.connection.cursor() as fallback_cursor:
                fallback_cursor.execute("DROP VIEW IF EXISTS public.grants_search_docs")
        cursor.execute(SERVING_SQL)
        cursor.execute("REFRESH MATERIALIZED VIEW public.grants_search_docs")
    database.connection.commit()

