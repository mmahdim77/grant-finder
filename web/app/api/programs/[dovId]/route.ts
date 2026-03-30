import { NextRequest, NextResponse } from "next/server";

import { getPool } from "@/lib/db";
import { needsWebsiteExtractionFromProgramRow } from "@/lib/programWebsiteProfile";

type Params = { params: Promise<{ dovId: string }> };

const PROGRAM_SQL = `
    SELECT
      p.dov_id,
      p.title_en,
      p.short_description,
      p.long_description,
      p.organization,
      p.organization_url,
      p.program_status,
      p.application_status,
      p.intake,
      p.intake_method,
      p.intake_start_date,
      p.intake_close_date,
      p.program_close_date,
      p.repayable,
      p.floor,
      p.ceiling,
      p.floor_formatted,
      p.ceiling_formatted,
      p.categories_json,
      p.how_it_works_plain,
      p.scope_plain,
      wp.extraction_status AS website_extraction_status,
      wp.extracted_json AS website_extracted_json,
      wp.extraction_error AS website_extraction_error,
      wp.updated_at AS website_updated_at,
      wp.final_url AS website_final_url,
      wp.model_name AS website_model_name
    FROM public.ic_programs p
    LEFT JOIN public.ic_program_website_profiles wp ON wp.dov_id = p.dov_id
    WHERE p.dov_id = $1
`;

const HISTORICAL_SQL = `
    SELECT
      gc.ref_number,
      gc.prog_name_en,
      gc.agreement_title_en,
      gc.recipient_legal_name,
      gc.recipient_country,
      gc.recipient_province,
      gc.agreement_start_date,
      gc.agreement_end_date,
      gc.agreement_value,
      gc.description_en,
      gc.expected_results_en,
      pl.match_confidence
    FROM public.program_links pl
    JOIN public.grants_clean gc ON gc.ref_number = pl.grant_ref_number
    WHERE pl.current_dov_id = $1
    ORDER BY pl.match_confidence DESC
    LIMIT 8
`;

/**
 * Query `?historical=0` to skip the related-grants query and return `historical: []`
 * for faster first paint when the website profile already exists.
 */
export async function GET(request: NextRequest, { params }: Params) {
  const { dovId } = await params;
  const includeHistorical = request.nextUrl.searchParams.get("historical") !== "0";
  const pool = getPool();

  const [programRes, historicalRes] = await Promise.all([
    pool.query(PROGRAM_SQL, [dovId]),
    includeHistorical ? pool.query(HISTORICAL_SQL, [dovId]) : Promise.resolve({ rows: [] as unknown[] })
  ]);

  if (!programRes.rows.length) {
    return NextResponse.json({ error: "Program not found" }, { status: 404 });
  }

  const programRow = programRes.rows[0] as Record<string, unknown>;
  const needsWebsiteExtraction = needsWebsiteExtractionFromProgramRow(programRow);

  return NextResponse.json({
    program: programRes.rows[0],
    historical: historicalRes.rows,
    needsWebsiteExtraction,
  });
}
