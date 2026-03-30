export type SearchProfile = {
  companyName: string;
  province: string;
  organizationType: string;
  industryText: string;
  projectSummary: string;
  requestedFunding: number;
  projectDurationMonths: number;
  repayableAccepted: boolean;
  supportTypes: string[];
  collaborationNeeded: boolean;
};

export type ProgramRow = {
  dov_id: string;
  title_en: string;
  organization: string;
  application_status: string;
  program_status: string;
  repayable: string;
  ceiling: number | null;
  floor: number | null;
  max_project_months: number | null;
  categories_json: Record<string, boolean>;
  lexical_rank: number;
  semantic_rank: number;
};

const clamp = (value: number, min = 0, max = 1) =>
  Math.min(max, Math.max(min, value));

function normalizeSupportType(support: string): string {
  return support.trim();
}

function supportFit(profile: SearchProfile, categories: Record<string, boolean>): number {
  if (!profile.supportTypes.length) return 0.5;
  const hits = profile.supportTypes.filter(
    (type) => categories[normalizeSupportType(type)] === true
  ).length;
  return hits / profile.supportTypes.length;
}

function budgetFit(profile: SearchProfile, floor: number | null, ceiling: number | null): number {
  const desired = profile.requestedFunding;
  if (!desired || desired <= 0) return 0.5;
  if (floor && desired < floor) return clamp(1 - (floor - desired) / floor, 0, 1);
  if (ceiling && desired > ceiling) return clamp(1 - (desired - ceiling) / desired, 0, 1);
  return 1;
}

function durationFit(profile: SearchProfile, maxMonths: number | null): number {
  if (!profile.projectDurationMonths || !maxMonths) return 0.5;
  if (profile.projectDurationMonths <= maxMonths) return 1;
  return clamp(maxMonths / profile.projectDurationMonths);
}

function repayableFit(profile: SearchProfile, repayable: string): number {
  if (profile.repayableAccepted) return 1;
  return repayable.toLowerCase() === "yes" ? 0 : 1;
}

function availabilityFit(programStatus: string, applicationStatus: string): number {
  const open = programStatus.toLowerCase() === "open" ? 1 : 0.4;
  const accepting =
    applicationStatus.toLowerCase() === "accepting applications" ? 1 : 0.3;
  return (open + accepting) / 2;
}

export function scoreProgram(
  profile: SearchProfile,
  row: ProgramRow,
  historicalEvidenceFit: number
) {
  const eligibilityFit =
    0.35 * availabilityFit(row.program_status, row.application_status) +
    0.25 * supportFit(profile, row.categories_json || {}) +
    0.2 * budgetFit(profile, row.floor, row.ceiling) +
    0.1 * durationFit(profile, row.max_project_months) +
    0.1 * repayableFit(profile, row.repayable);

  const semanticFit = clamp(0.7 * row.semantic_rank + 0.3 * row.lexical_rank);
  const qualityConfidence = clamp(
    (row.semantic_rank > 0 ? 0.4 : 0.1) +
      (row.lexical_rank > 0 ? 0.3 : 0.1) +
      (row.categories_json ? 0.3 : 0.1)
  );

  const total =
    0.35 * eligibilityFit +
    0.3 * semanticFit +
    0.25 * historicalEvidenceFit +
    0.1 * qualityConfidence;

  return {
    total: clamp(total),
    components: {
      eligibilityFit: clamp(eligibilityFit),
      semanticFit: clamp(semanticFit),
      historicalEvidenceFit: clamp(historicalEvidenceFit),
      qualityConfidence: clamp(qualityConfidence)
    }
  };
}
