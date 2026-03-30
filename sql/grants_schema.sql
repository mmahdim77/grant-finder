-- Base table for Proactive Disclosure — Grants and Contributions (CSV).
-- Load with: psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f sql/grants_schema.sql
-- Then bulk-load rows (see README).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS public.grants (
    ref_number text NOT NULL,
    amendment_number text,
    amendment_date text,
    agreement_type text,
    recipient_type text,
    recipient_business_number text,
    recipient_legal_name text,
    recipient_operating_name text,
    research_organization_name text,
    recipient_country text,
    recipient_province text,
    recipient_city text,
    recipient_postal_code text,
    federal_riding_name_en text,
    federal_riding_name_fr text,
    federal_riding_number text,
    prog_name_en text,
    prog_name_fr text,
    prog_purpose_en text,
    prog_purpose_fr text,
    agreement_title_en text,
    agreement_title_fr text,
    agreement_number text,
    agreement_value numeric,
    foreign_currency_type text,
    foreign_currency_value numeric,
    agreement_start_date date,
    agreement_end_date date,
    coverage text,
    description_en text,
    description_fr text,
    naics_identifier text,
    expected_results_en text,
    expected_results_fr text,
    additional_information_en text,
    additional_information_fr text,
    owner_org text,
    owner_org_title text
);
