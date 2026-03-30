import { NextRequest, NextResponse } from "next/server";

import { getPool } from "@/lib/db";
import { hasCompleteWebsiteProfile } from "@/lib/programWebsiteProfile";
import { runWebsiteExtractionForDov } from "@/lib/runWebsiteExtraction";

type Params = { params: Promise<{ dovId: string }> };

export const maxDuration = 600;

export async function POST(_request: NextRequest, { params }: Params) {
  const { dovId } = await params;
  const pool = getPool();

  const existing = await pool.query(
    `
    SELECT
      extraction_status AS website_extraction_status,
      extracted_json AS website_extracted_json,
      extraction_error AS website_extraction_error,
      updated_at AS website_updated_at,
      final_url AS website_final_url,
      model_name AS website_model_name
    FROM public.ic_program_website_profiles
    WHERE dov_id = $1
    `,
    [dovId]
  );

  const row = existing.rows[0];
  if (row && hasCompleteWebsiteProfile(row)) {
    return NextResponse.json({
      cached: true,
      websiteProfile: row.website_extracted_json,
      websiteMeta: {
        status: row.website_extraction_status,
        updatedAt: row.website_updated_at,
        finalUrl: row.website_final_url,
        modelName: row.website_model_name,
      },
    });
  }

  const programCheck = await pool.query(
    `SELECT dov_id FROM public.ic_programs WHERE dov_id = $1 AND organization_url <> '' AND organization_url LIKE 'http%'`,
    [dovId]
  );
  if (!programCheck.rows.length) {
    return NextResponse.json(
      { error: "Program not found or has no HTTP organization URL to crawl." },
      { status: 400 }
    );
  }

  if (!process.env.OPEN_API_KEY && !process.env.OPENAI_API_KEY) {
    return NextResponse.json(
      { error: "Server missing OPEN_API_KEY (or OPENAI_API_KEY) for website extraction." },
      { status: 503 }
    );
  }

  const run = await runWebsiteExtractionForDov(dovId);

  const after = await pool.query(
    `
    SELECT
      extraction_status AS website_extraction_status,
      extracted_json AS website_extracted_json,
      extraction_error AS website_extraction_error,
      updated_at AS website_updated_at,
      final_url AS website_final_url,
      model_name AS website_model_name
    FROM public.ic_program_website_profiles
    WHERE dov_id = $1
    `,
    [dovId]
  );

  const profile = after.rows[0];
  if (!run.ok) {
    return NextResponse.json(
      {
        cached: false,
        ok: false,
        exitCode: run.exitCode,
        stderr: run.stderr,
        stdout: run.stdout,
        websiteProfile: profile?.website_extracted_json ?? null,
        websiteMeta: profile
          ? {
              status: profile.website_extraction_status,
              error: profile.website_extraction_error,
              updatedAt: profile.website_updated_at,
              finalUrl: profile.website_final_url,
              modelName: profile.website_model_name,
            }
          : null,
      },
      { status: 502 }
    );
  }

  return NextResponse.json({
    cached: false,
    ok: true,
    websiteProfile: profile?.website_extracted_json ?? null,
    websiteMeta: profile
      ? {
          status: profile.website_extraction_status,
          error: profile.website_extraction_error,
          updatedAt: profile.website_updated_at,
          finalUrl: profile.website_final_url,
          modelName: profile.website_model_name,
        }
      : null,
  });
}
