/**
 * Matches server rules for when `ic_program_website_profiles` has a usable
 * structured extraction (same bar as skipping on-demand crawl).
 */
export function hasCompleteWebsiteProfile(row: {
  website_extraction_status?: unknown;
  website_extracted_json?: unknown;
}): boolean {
  const status = String(row.website_extraction_status ?? "")
    .trim()
    .toLowerCase();
  if (status !== "success") return false;
  const j = row.website_extracted_json;
  if (j == null || typeof j !== "object" || Array.isArray(j)) return false;
  const pi = (j as Record<string, unknown>).program_identity;
  return pi != null && typeof pi === "object" && !Array.isArray(pi);
}

export function needsWebsiteExtractionFromProgramRow(row: Record<string, unknown>): boolean {
  return !hasCompleteWebsiteProfile({
    website_extraction_status: row.website_extraction_status,
    website_extracted_json: row.website_extracted_json
  });
}
