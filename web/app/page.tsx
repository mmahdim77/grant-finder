"use client";

import { FormEvent, useMemo, useState } from "react";

import { ProgramDetailsSheet } from "@/components/ProgramDetailsSheet";
import type { HistoricalGrant } from "@/types/historicalGrant";

const supportGroups = [
  {
    title: "Financial support",
    options: [
      { key: "funding", label: "Funding" },
      { key: "taxCredits", label: "Tax credits" },
      { key: "loansAndCapitalInvestment", label: "Loans/capital investment" },
      { key: "wageSubsidiesAndInterns", label: "Wage subsidies/interns" }
    ]
  },
  {
    title: "Strategic support",
    options: [
      { key: "expertAdvice", label: "Expert advice" },
      { key: "researchersAndFacilities", label: "Researchers/facilities" },
      { key: "partneringAndCollaboration", label: "Partnering/collaboration" },
      { key: "otherSupport", label: "Other support" }
    ]
  }
] as const;

type SearchResult = {
  dovId: string;
  title: string;
  organization: string;
  organizationUrl: string;
  shortDescription: string;
  applicationStatus: string;
  programStatus: string;
  intake: string;
  intakeMethod: string;
  intakeStartDate: string;
  intakeCloseDate: string;
  programCloseDate: string;
  score: number;
  floor: number | null;
  ceiling: number | null;
  floorFormatted?: string | null;
  ceilingFormatted?: string | null;
  repayable: string;
  maxProjectMonths: number | null;
  matchedSupportTypes: string[];
  supportFlags: string[];
  topHistoricalValue: number;
  reasons: string[];
  components: {
    eligibilityFit: number;
    semanticFit: number;
    historicalEvidenceFit: number;
    qualityConfidence: number;
  };
  historical: HistoricalGrant[];
};

function formatCurrency(value: number | null): string {
  if (!value || value <= 0) return "N/A";
  return `$${value.toLocaleString()}`;
}

function formatGrantDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric"
  });
}

function formatAgreementValue(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `$${Number(value).toLocaleString()}`;
}

function displayText(value: string | null | undefined): string {
  const t = (value ?? "").trim();
  return t.length ? t : "—";
}

/** Coerce search API historical rows (handles older cached payloads). */
function normalizeHistoricalGrant(raw: unknown): HistoricalGrant | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  const refNumber = r.refNumber ?? r.ref_number;
  if (!refNumber) return null;
  return {
    refNumber: String(refNumber),
    progNameEn: (r.progNameEn ?? r.prog_name_en ?? r.programName ?? null) as string | null,
    agreementTitleEn: (r.agreementTitleEn ?? r.agreement_title_en ?? null) as string | null,
    descriptionEn: (r.descriptionEn ?? r.description_en ?? null) as string | null,
    recipientLegalName: (r.recipientLegalName ?? r.recipient_legal_name ?? r.recipient ?? null) as string | null,
    recipientCountry: (r.recipientCountry ?? r.recipient_country ?? null) as string | null,
    recipientProvince: (r.recipientProvince ?? r.recipient_province ?? r.province ?? null) as string | null,
    agreementStartDate: (r.agreementStartDate ?? r.agreement_start_date ?? null) as string | null,
    agreementEndDate: (r.agreementEndDate ?? r.agreement_end_date ?? null) as string | null,
    agreementValue:
      typeof r.agreementValue === "number"
        ? r.agreementValue
        : r.agreementValue != null
          ? Number(r.agreementValue)
          : typeof r.agreement_value === "number"
            ? r.agreement_value
            : r.agreement_value != null
              ? Number(r.agreement_value)
              : null,
    expectedResultsEn: (r.expectedResultsEn ?? r.expected_results_en ?? null) as string | null,
    sourceUrl: (r.sourceUrl ?? null) as string | null
  };
}

function percentage(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export default function HomePage() {
  const [loading, setLoading] = useState(false);
  const [results, setResults] = useState<SearchResult[]>([]);
  const [error, setError] = useState("");
  const [selectedSupport, setSelectedSupport] = useState<string[]>(["funding"]);
  const [openMenuId, setOpenMenuId] = useState<string | null>(null);
  const [expandedHistoryIds, setExpandedHistoryIds] = useState<string[]>([]);
  const [programSheet, setProgramSheet] = useState<{
    open: boolean;
    phase: "loading" | "extracting" | "ready" | "error";
    titleFallback: string;
    program: Record<string, unknown> | null;
    historical: HistoricalGrant[];
    websiteExtracted: unknown | null;
    websiteMeta: {
      status?: string;
      error?: string;
      updatedAt?: string | null;
      finalUrl?: string | null;
      modelName?: string | null;
    } | null;
    errorMessage?: string;
  }>({
    open: false,
    phase: "loading",
    titleFallback: "",
    program: null,
    historical: [],
    websiteExtracted: null,
    websiteMeta: null
  });
  const [historyDetails, setHistoryDetails] = useState<HistoricalGrant | null>(null);
  const [historyModalOpen, setHistoryModalOpen] = useState(false);

  const [form, setForm] = useState({
    companyName: "",
    province: "ON",
    organizationType: "for-profit",
    industryText: "",
    projectSummary: "",
    requestedFunding: "",
    projectDurationMonths: "",
    repayableAccepted: false,
    collaborationNeeded: false
  });

  const selectedSupportSet = useMemo(
    () => new Set(selectedSupport),
    [selectedSupport]
  );

  function statusMeta(programStatus: string) {
    const normalized = (programStatus || "").toLowerCase();
    const isOpen = normalized.includes("open");
    return {
      isOpen,
      colorClass: isOpen ? "status-open" : "status-closed",
      text: isOpen ? "Open" : "Closed"
    };
  }

  function isAcceptingApplications(applicationStatus: string) {
    return applicationStatus.toLowerCase().includes("accept");
  }

  /** Past grants are loaded after the program row + website profile (cheap GET) so the sheet can open quickly. */
  function scheduleHistoricalLoad(dovId: string) {
    fetch(`/api/programs/${encodeURIComponent(dovId)}/historical`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((data) => {
        const rawHistorical = data?.historical || [];
        const historical = rawHistorical
          .map((raw: unknown) => normalizeHistoricalGrant(raw))
          .filter((g: HistoricalGrant | null): g is HistoricalGrant => g !== null);
        setProgramSheet((prev) => {
          if (!prev.open) return prev;
          const prevDov = prev.program?.dov_id ?? prev.program?.dovId;
          if (String(prevDov) !== String(dovId)) return prev;
          return { ...prev, historical };
        });
      })
      .catch(() => {});
  }

  async function openProgramDetails(dovId: string, fallbackTitle: string) {
    setProgramSheet({
      open: true,
      phase: "loading",
      titleFallback: fallbackTitle,
      program: null,
      historical: [],
      websiteExtracted: null,
      websiteMeta: null
    });
    try {
      const response = await fetch(`/api/programs/${encodeURIComponent(dovId)}?historical=0`);
      if (!response.ok) throw new Error("Failed to load program details.");
      const payload = await response.json();
      const program = (payload?.program || {}) as Record<string, unknown>;
      let websiteExtracted: unknown = program.website_extracted_json ?? null;
      let websiteMeta = {
        status: program.website_extraction_status as string | undefined,
        error: program.website_extraction_error as string | undefined,
        updatedAt: program.website_updated_at as string | null | undefined,
        finalUrl: program.website_final_url as string | null | undefined,
        modelName: program.website_model_name as string | null | undefined
      };

      if (payload.needsWebsiteExtraction) {
        setProgramSheet({
          open: true,
          phase: "extracting",
          titleFallback: fallbackTitle,
          program,
          historical: [],
          websiteExtracted,
          websiteMeta
        });
        const extractRes = await fetch(`/api/programs/${encodeURIComponent(dovId)}/extract-website`, {
          method: "POST"
        });
        const extractJson = (await extractRes.json().catch(() => ({}))) as Record<string, unknown>;
        if (extractJson.websiteProfile !== undefined) {
          websiteExtracted = extractJson.websiteProfile;
        }
        const em = extractJson.websiteMeta as
          | {
              status?: string;
              error?: string;
              updatedAt?: string | null;
              finalUrl?: string | null;
              modelName?: string | null;
            }
          | undefined;
        if (em && typeof em === "object") {
          websiteMeta = { ...websiteMeta, ...em };
        }
        if (!extractRes.ok) {
          const msg =
            (extractJson.error as string | undefined) ||
            (typeof extractJson.stderr === "string" ? extractJson.stderr.slice(0, 400) : undefined) ||
            "Website extraction did not complete successfully.";
          setProgramSheet({
            open: true,
            phase: "error",
            titleFallback: fallbackTitle,
            program,
            historical: [],
            websiteExtracted,
            websiteMeta,
            errorMessage: msg
          });
          scheduleHistoricalLoad(dovId);
          return;
        }
      }

      setProgramSheet({
        open: true,
        phase: "ready",
        titleFallback: fallbackTitle,
        program,
        historical: [],
        websiteExtracted,
        websiteMeta
      });
      scheduleHistoricalLoad(dovId);
    } catch (err) {
      setProgramSheet({
        open: true,
        phase: "error",
        titleFallback: fallbackTitle,
        program: null,
        historical: [],
        websiteExtracted: null,
        websiteMeta: null,
        errorMessage: err instanceof Error ? err.message : "Unknown error"
      });
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      const response = await fetch("/api/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          requestedFunding: Number(form.requestedFunding || 0),
          projectDurationMonths: Number(form.projectDurationMonths || 0),
          supportTypes: selectedSupport,
          limit: 20
        })
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Search failed");
      setResults(payload.programs || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="shell">
      <header className="hero">
        <h1>Publicus Grants Discovery</h1>
        <p>Match your project to programs with transparent scoring and grant evidence.</p>
      </header>

      <section className="grid">
        <form className="card form-card" onSubmit={onSubmit}>
          <h2>Search profile</h2>
          <label className="label">
            Company name
            <input
              value={form.companyName}
              onChange={(e) => setForm({ ...form, companyName: e.target.value })}
              required
            />
          </label>

          <div className="input-2col">
            <label className="label">
              Province
              <select
                value={form.province}
                onChange={(e) => setForm({ ...form, province: e.target.value })}
              >
                {["AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"].map(
                  (province) => (
                    <option key={province} value={province}>
                      {province}
                    </option>
                  )
                )}
              </select>
            </label>

            <label className="label">
              Organization type
              <select
                value={form.organizationType}
                onChange={(e) => setForm({ ...form, organizationType: e.target.value })}
              >
                <option value="for-profit">For-profit</option>
                <option value="not-for-profit">Not-for-profit</option>
                <option value="academia">Academia</option>
                <option value="indigenous">Indigenous organization</option>
                <option value="government">Government</option>
              </select>
            </label>
          </div>

          <label className="label">
            Industry / NAICS hints
            <input
              value={form.industryText}
              onChange={(e) => setForm({ ...form, industryText: e.target.value })}
              placeholder="e.g. software, cybersecurity, manufacturing"
            />
          </label>

          <label className="label">
            Project summary
            <textarea
              value={form.projectSummary}
              onChange={(e) => setForm({ ...form, projectSummary: e.target.value })}
              required
            />
          </label>

          <div className="input-2col">
            <label className="label">
              Requested funding (CAD) <span className="optional">Optional</span>
              <input
                type="number"
                min={0}
                value={form.requestedFunding}
                onChange={(e) => setForm({ ...form, requestedFunding: e.target.value })}
                placeholder="Leave blank if unknown"
              />
            </label>

            <label className="label">
              Project duration (months) <span className="optional">Optional</span>
              <input
                type="number"
                min={0}
                value={form.projectDurationMonths}
                onChange={(e) => setForm({ ...form, projectDurationMonths: e.target.value })}
                placeholder="Leave blank if unknown"
              />
            </label>
          </div>

          <div className="label support-head">
            Support types <span className="support-sub">Select all that apply</span>
          </div>
          <div className="support-section">
            {supportGroups.map((group) => (
              <div key={group.title} className="support-group">
                <div className="support-group-title">{group.title}</div>
                <div className="support-grid">
                  {group.options.map((option) => (
                    <label key={option.key} className="support-chip">
                      <input
                        type="checkbox"
                        checked={selectedSupportSet.has(option.key)}
                        onChange={(e) => {
                          if (e.target.checked) {
                            setSelectedSupport((prev) => [...prev, option.key]);
                          } else {
                            setSelectedSupport((prev) => prev.filter((v) => v !== option.key));
                          }
                        }}
                      />
                      <span>{option.label}</span>
                    </label>
                  ))}
                </div>
              </div>
            ))}
          </div>

          <div className="toggles">
            <label className="support-row">
              <input
                type="checkbox"
                checked={form.repayableAccepted}
                onChange={(e) => setForm({ ...form, repayableAccepted: e.target.checked })}
              />
              Repayable support accepted
            </label>

            <label className="support-row">
              <input
                type="checkbox"
                checked={form.collaborationNeeded}
                onChange={(e) => setForm({ ...form, collaborationNeeded: e.target.checked })}
              />
              Collaboration needed
            </label>
          </div>

          <button type="submit" className="submit" disabled={loading}>
            {loading ? "Scoring programs..." : "Find Best Programs"}
          </button>
        </form>

        <section className="results">
          {error ? <div className="card result">{error}</div> : null}
          {!results.length && !error ? (
            <div className="card result empty-state">
              Submit the form to see ranked grants and related past awards.
            </div>
          ) : null}
          {results.map((row) => {
            const status = statusMeta(row.programStatus);
            const accepting = isAcceptingApplications(row.applicationStatus);
            const hasFloor = Boolean(row.floorFormatted || row.floor);
            const hasCeiling = Boolean(row.ceilingFormatted || row.ceiling);
            return (
              <article key={row.dovId} className="card result">
                <div className="result-head">
                  <div className="title-wrap">
                    <span className={`status-dot ${status.colorClass}`} title="HOVER TEXT" />
                    <div className="title-block">
                      <h3>{row.title}</h3>
                      <a href={row.organizationUrl} target="_blank" rel="noreferrer" className="org-link">
                        {row.organization || "Organization"}
                      </a>
                    </div>
                  </div>
                  <div className="head-actions">
                    <div className="pill score">Match {(row.score * 100).toFixed(1)}%</div>
                    <button
                      type="button"
                      className="kebab-btn"
                      onClick={() => setOpenMenuId((prev) => (prev === row.dovId ? null : row.dovId))}
                      aria-label="Open program options"
                    >
                      ...
                    </button>
                    {openMenuId === row.dovId ? (
                      <div className="kebab-menu">
                        <button
                          type="button"
                          onClick={() => {
                            setOpenMenuId(null);
                            openProgramDetails(row.dovId, row.title);
                          }}
                        >
                          Details
                        </button>
                      </div>
                    ) : null}
                  </div>
                </div>

                <p className="short-description">{row.shortDescription || "No short description available."}</p>

                {hasFloor || hasCeiling ? (
                  <div className="fact-row">
                    {hasFloor ? (
                      <span className="fact-pill">Floor: {row.floorFormatted || formatCurrency(row.floor)}</span>
                    ) : null}
                    {hasCeiling ? (
                      <span className="fact-pill">Ceiling: {row.ceilingFormatted || formatCurrency(row.ceiling)}</span>
                    ) : null}
                  </div>
                ) : null}

                <div className="metrics">
                  <span className="pill">Eligibility {percentage(row.components.eligibilityFit)}</span>
                  <span className="pill">Semantic {percentage(row.components.semanticFit)}</span>
                  <span className="pill">Historical {percentage(row.components.historicalEvidenceFit)}</span>
                  <span className="pill">Confidence {percentage(row.components.qualityConfidence)}</span>
                </div>

                <div className="result-footer">
                  <div className="apply-state" title={accepting ? "Accepting applications" : "Not accepting applications"}>
                    <span className="apply-icon">{accepting ? "✅" : "⛔"}</span>
                    <span>{accepting ? "Accepting applications" : "Not accepting applications"}</span>
                  </div>
                  <a className="visit-btn" href={row.organizationUrl} target="_blank" rel="noreferrer">
                    Visit program website
                  </a>
                </div>

                <div className="history-section">
                  <button
                    type="button"
                    className="expand-history-btn"
                    onClick={() =>
                      setExpandedHistoryIds((prev) =>
                        prev.includes(row.dovId) ? prev.filter((id) => id !== row.dovId) : [...prev, row.dovId]
                      )
                    }
                  >
                    {expandedHistoryIds.includes(row.dovId) ? "Hide related past grants" : "Show related past grants"}
                  </button>

                  {expandedHistoryIds.includes(row.dovId) ? (
                    <div className="history-scroll history-scroll--apple">
                      {row.historical?.length ? (
                        row.historical
                          .map((h) => normalizeHistoricalGrant(h))
                          .filter((g): g is HistoricalGrant => g !== null)
                          .map((grant) => (
                            <article key={grant.refNumber} className="grant-card-apple">
                              <div className="grant-card-apple__inner">
                                <h4 className="grant-card-apple__title">
                                  {displayText(grant.progNameEn)}
                                </h4>
                                <p className="grant-card-apple__subtitle">
                                  {displayText(grant.agreementTitleEn)}
                                </p>
                                <p className="grant-card-apple__description">
                                  {displayText(grant.descriptionEn)}
                                </p>
                                <button
                                  type="button"
                                  className="grant-card-apple__detail"
                                  onClick={() => {
                                    setHistoryDetails(grant);
                                    setHistoryModalOpen(true);
                                  }}
                                >
                                  Details
                                </button>
                              </div>
                            </article>
                          ))
                      ) : (
                        <div className="history-item history-item--apple">
                          No related past grants available for this program yet.
                        </div>
                      )}
                    </div>
                  ) : null}
                </div>
              </article>
            );
          })}
        </section>
      </section>

      <ProgramDetailsSheet
        open={programSheet.open}
        phase={programSheet.phase}
        titleFallback={programSheet.titleFallback}
        program={programSheet.program}
        historical={programSheet.historical}
        websiteExtracted={programSheet.websiteExtracted}
        websiteMeta={programSheet.websiteMeta}
        errorMessage={programSheet.errorMessage}
        onClose={() => setProgramSheet((s) => ({ ...s, open: false }))}
      />

      {historyModalOpen && historyDetails ? (
        <div
          className="grant-detail-backdrop"
          role="presentation"
          onClick={() => setHistoryModalOpen(false)}
        >
          <div
            className="grant-detail-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="grant-detail-title"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="grant-detail-sheet__grab" aria-hidden />
            <div className="grant-detail-sheet__scroll">
              <header className="grant-detail-sheet__header">
                <p className="grant-detail-sheet__eyebrow">Past agreement</p>
                <h2 id="grant-detail-title" className="grant-detail-sheet__title">
                  {displayText(historyDetails.progNameEn)}
                </h2>
                <p className="grant-detail-sheet__subtitle">{displayText(historyDetails.agreementTitleEn)}</p>
                {historyDetails.refNumber ? (
                  <p className="grant-detail-sheet__ref">Reference {historyDetails.refNumber}</p>
                ) : null}
              </header>

              <section className="grant-detail-sheet__section" aria-label="Recipient">
                <h3 className="grant-detail-sheet__section-title">Recipient</h3>
                <dl className="grant-detail-kv">
                  <div className="grant-detail-kv__row">
                    <dt>Legal name</dt>
                    <dd>{displayText(historyDetails.recipientLegalName)}</dd>
                  </div>
                  <div className="grant-detail-kv__row">
                    <dt>Country</dt>
                    <dd>{displayText(historyDetails.recipientCountry)}</dd>
                  </div>
                  <div className="grant-detail-kv__row">
                    <dt>Province / region</dt>
                    <dd>{displayText(historyDetails.recipientProvince)}</dd>
                  </div>
                </dl>
              </section>

              <section className="grant-detail-sheet__section" aria-label="Agreement">
                <h3 className="grant-detail-sheet__section-title">Agreement</h3>
                <dl className="grant-detail-kv">
                  <div className="grant-detail-kv__row">
                    <dt>Start date</dt>
                    <dd>{formatGrantDate(historyDetails.agreementStartDate)}</dd>
                  </div>
                  <div className="grant-detail-kv__row">
                    <dt>End date</dt>
                    <dd>{formatGrantDate(historyDetails.agreementEndDate)}</dd>
                  </div>
                  <div className="grant-detail-kv__row">
                    <dt>Value</dt>
                    <dd>{formatAgreementValue(historyDetails.agreementValue)}</dd>
                  </div>
                </dl>
              </section>

              <section className="grant-detail-sheet__section" aria-label="Description">
                <h3 className="grant-detail-sheet__section-title">Description</h3>
                <p className="grant-detail-sheet__prose">{displayText(historyDetails.descriptionEn)}</p>
              </section>

              <section className="grant-detail-sheet__section" aria-label="Expected results">
                <h3 className="grant-detail-sheet__section-title">Expected results</h3>
                <p className="grant-detail-sheet__prose">{displayText(historyDetails.expectedResultsEn)}</p>
              </section>
            </div>

            <footer className="grant-detail-sheet__footer">
              {historyDetails.sourceUrl ? (
                <a
                  className="grant-detail-sheet__link"
                  href={historyDetails.sourceUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  View on Open Government
                </a>
              ) : null}
              <button type="button" className="grant-detail-sheet__done" onClick={() => setHistoryModalOpen(false)}>
                Done
              </button>
            </footer>
          </div>
        </div>
      ) : null}
    </main>
  );
}
