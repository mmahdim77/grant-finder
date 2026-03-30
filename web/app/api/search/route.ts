import { NextRequest, NextResponse } from "next/server";
import OpenAI from "openai";
import { z } from "zod";

import { getPool } from "@/lib/db";
import { scoreProgram, SearchProfile } from "@/lib/scoring";

const requestSchema = z.object({
  companyName: z.string().min(1),
  province: z.string().min(1),
  organizationType: z.string().min(1),
  industryText: z.string().default(""),
  projectSummary: z.string().min(1),
  requestedFunding: z.number().nonnegative().optional().default(0),
  projectDurationMonths: z.number().int().nonnegative().optional().default(0),
  repayableAccepted: z.boolean(),
  supportTypes: z.array(z.string()).default([]),
  collaborationNeeded: z.boolean().default(false),
  limit: z.number().int().positive().max(50).default(15)
});

function buildQueryText(profile: SearchProfile): string {
  return [
    profile.organizationType,
    profile.industryText,
    profile.projectSummary,
    profile.collaborationNeeded ? "partnering collaboration" : "",
    profile.supportTypes.join(" ")
  ]
    .join(" ")
    .trim();
}

function labelSupportType(key: string): string {
  const labels: Record<string, string> = {
    funding: "Funding",
    taxCredits: "Tax credits",
    expertAdvice: "Expert advice",
    otherSupport: "Other support",
    wageSubsidiesAndInterns: "Wage subsidies/interns",
    researchersAndFacilities: "Researchers/facilities",
    loansAndCapitalInvestment: "Loans/capital investment",
    partneringAndCollaboration: "Partnering/collaboration"
  };
  return labels[key] ?? key;
}

export async function POST(request: NextRequest) {
  try {
    const raw = await request.json();
    const payload = requestSchema.parse(raw);
    const profile: SearchProfile = payload;
    const pool = getPool();
    const queryText = buildQueryText(profile);

    const openaiApiKey = process.env.OPEN_API_KEY || process.env.OPENAI_API_KEY;
    let semanticMap = new Map<string, number>();
    if (openaiApiKey) {
      const client = new OpenAI({ apiKey: openaiApiKey });
      const embedding = await client.embeddings.create({
        model: process.env.OPENAI_EMBEDDING_MODEL || "text-embedding-3-small",
        input: queryText || payload.projectSummary
      });
      const vectorLiteral = `[${embedding.data[0].embedding.join(",")}]`;

      const semanticRows = await pool.query<{
      source_key: string;
      semantic_rank: number;
    }>(
      `
      SELECT se.source_key, 1 - (se.embedding <=> $1::vector) AS semantic_rank
      FROM public.search_embeddings se
      WHERE se.source_table = 'ic_programs'
      ORDER BY se.embedding <=> $1::vector
      LIMIT 300
      `,
        [vectorLiteral]
      );
      semanticMap = new Map(
        semanticRows.rows.map((row: { source_key: string; semantic_rank: number }) => [
          row.source_key,
          Number(row.semantic_rank)
        ])
      );
    }

    const programRows = await pool.query<{
      dov_id: string;
      title_en: string;
      short_description: string;
      organization: string;
      organization_url: string;
      application_status: string;
      program_status: string;
      intake: string;
      intake_method: string;
      intake_start_date: string;
      intake_close_date: string;
      program_close_date: string;
      repayable: string;
      ceiling: number | null;
      floor: number | null;
      max_project_months: number | null;
      categories_json: Record<string, boolean>;
      lexical_rank: number;
    }>(
      `
      SELECT
        p.dov_id,
        p.title_en,
        p.short_description,
        p.organization,
        p.organization_url,
        p.application_status,
        p.program_status,
        p.intake,
        p.intake_method,
        p.intake_start_date,
        p.intake_close_date,
        p.program_close_date,
        p.repayable,
        p.ceiling,
        p.floor,
        p.max_project_months,
        p.categories_json,
        ts_rank_cd(
          to_tsvector('english', concat_ws(' ', p.title_en, p.short_description, p.long_description, p.how_it_works_plain)),
          plainto_tsquery('english', $1)
        ) AS lexical_rank
      FROM public.ic_programs p
      WHERE p.program_status = 'Open'
      ORDER BY lexical_rank DESC
      LIMIT 300
      `,
      [queryText || "grant program funding"]
    );

    const evidenceRows = await pool.query<{
      current_dov_id: string;
      evidence_fit: number;
      historical_rows: unknown;
    }>(
      `
      SELECT
        pl.current_dov_id,
        avg(pl.match_confidence) AS evidence_fit,
        json_agg(
          json_build_object(
            'refNumber', gc.ref_number,
            'progNameEn', gc.prog_name_en,
            'agreementTitleEn', gc.agreement_title_en,
            'descriptionEn', gc.description_en,
            'recipientLegalName', gc.recipient_legal_name,
            'recipientCountry', gc.recipient_country,
            'recipientProvince', gc.recipient_province,
            'agreementStartDate', gc.agreement_start_date,
            'agreementEndDate', gc.agreement_end_date,
            'agreementValue', gc.agreement_value,
            'expectedResultsEn', gc.expected_results_en,
            'agreementType', gc.agreement_type_norm,
            'sourceUrl',
            concat(
              'https://search.open.canada.ca/grants/?sort=agreement_start_date+desc&page=1&search_text=%22',
              gc.ref_number,
              '%22'
            )
          )
          ORDER BY pl.match_confidence DESC
        ) FILTER (WHERE gc.ref_number IS NOT NULL) AS historical_rows
      FROM public.program_links pl
      LEFT JOIN public.grants_clean gc ON gc.ref_number = pl.grant_ref_number
      GROUP BY pl.current_dov_id
      `
    );
    const evidenceMap = new Map(
      evidenceRows.rows.map((row: {
        current_dov_id: string;
        evidence_fit: number;
        historical_rows: unknown;
      }) => [
        row.current_dov_id,
        {
          evidenceFit: Number(row.evidence_fit || 0),
          historicalRows: Array.isArray(row.historical_rows)
            ? (row.historical_rows as unknown[])
            : []
        }
      ])
    );

    const scored = programRows.rows.map((row: {
      dov_id: string;
      title_en: string;
      short_description: string;
      organization: string;
      organization_url: string;
      application_status: string;
      program_status: string;
      intake: string;
      intake_method: string;
      intake_start_date: string;
      intake_close_date: string;
      program_close_date: string;
      repayable: string;
      ceiling: number | null;
      floor: number | null;
      max_project_months: number | null;
      categories_json: Record<string, boolean>;
      lexical_rank: number;
    }) => {
      const semanticRank = semanticMap.get(row.dov_id) ?? 0;
      const evidence = evidenceMap.get(row.dov_id) ?? {
        evidenceFit: 0,
        historicalRows: []
      };

      const result = scoreProgram(
        profile,
        { ...row, semantic_rank: semanticRank },
        evidence.evidenceFit
      );

      const matchedSupportTypes = profile.supportTypes.filter(
        (key) => row.categories_json?.[key]
      );
      const topHistoricalValue = Math.max(
        0,
        ...evidence.historicalRows
          .map((item: unknown) =>
            typeof item === "object" && item !== null && "agreementValue" in item
              ? Number((item as { agreementValue?: number }).agreementValue || 0)
              : 0
          )
          .slice(0, 3)
      );

      const reasons = [
        matchedSupportTypes.length
          ? `Matches support needs: ${matchedSupportTypes
              .slice(0, 3)
              .map(labelSupportType)
              .join(", ")}`
          : "General fit across multiple support dimensions",
        row.ceiling && profile.requestedFunding <= row.ceiling
          ? "Requested funding fits within the published ceiling"
          : "No strict ceiling published; funding fit estimated from historicals",
        evidence.historicalRows.length
          ? `Includes ${evidence.historicalRows.length} related historical awards`
          : "Historical linkage not yet available for this program"
      ];

      return {
        dovId: row.dov_id,
        title: row.title_en,
        shortDescription: row.short_description,
        organization: row.organization,
        organizationUrl: row.organization_url,
        applicationStatus: row.application_status,
        programStatus: row.program_status,
        intake: row.intake,
        intakeMethod: row.intake_method,
        intakeStartDate: row.intake_start_date,
        intakeCloseDate: row.intake_close_date,
        programCloseDate: row.program_close_date,
        repayable: row.repayable,
        ceiling: row.ceiling,
        floor: row.floor,
        ceilingFormatted: row.ceiling ? `$${row.ceiling.toLocaleString()}` : null,
        floorFormatted: row.floor ? `$${row.floor.toLocaleString()}` : null,
        maxProjectMonths: row.max_project_months,
        matchedSupportTypes,
        supportFlags: Object.entries(row.categories_json || {})
          .filter(([, value]) => Boolean(value))
          .map(([key]) => labelSupportType(key)),
        topHistoricalValue,
        score: result.total,
        components: result.components,
        reasons,
        historical: evidence.historicalRows.slice(0, 3)
      };
    });

    scored.sort((a, b) => b.score - a.score);

    return NextResponse.json({
      query: payload,
      total: scored.length,
      programs: scored.slice(0, payload.limit)
    });
  } catch (error) {
    return NextResponse.json(
      { error: error instanceof Error ? error.message : "Unknown error" },
      { status: 400 }
    );
  }
}
