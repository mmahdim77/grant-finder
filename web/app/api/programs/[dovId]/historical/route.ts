import { NextRequest, NextResponse } from "next/server";

import { getPool } from "@/lib/db";

type Params = { params: Promise<{ dovId: string }> };

/** Related past grants only — for lazy loading after the program profile is shown. */
export async function GET(_request: NextRequest, { params }: Params) {
  const { dovId } = await params;
  const pool = getPool();

  const programExists = await pool.query(`SELECT 1 FROM public.ic_programs WHERE dov_id = $1`, [dovId]);
  if (!programExists.rows.length) {
    return NextResponse.json({ error: "Program not found" }, { status: 404 });
  }

  const historical = await pool.query(
    `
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
    `,
    [dovId]
  );

  return NextResponse.json({ historical: historical.rows });
}
