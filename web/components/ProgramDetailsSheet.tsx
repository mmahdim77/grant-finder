"use client";

import type { ReactNode } from "react";

import type { HistoricalGrant } from "@/types/historicalGrant";

type WebsiteMeta = {
  status?: string;
  error?: string;
  updatedAt?: string | null;
  finalUrl?: string | null;
  modelName?: string | null;
};

export type ProgramDetailsSheetProps = {
  open: boolean;
  phase: "loading" | "extracting" | "ready" | "error";
  titleFallback: string;
  program: Record<string, unknown> | null;
  historical: HistoricalGrant[];
  websiteExtracted: unknown | null;
  websiteMeta: WebsiteMeta | null;
  errorMessage?: string;
  onClose: () => void;
};

function displayText(value: string | null | undefined): string {
  const t = (value ?? "").trim();
  return t.length ? t : "—";
}

function formatIsoDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  });
}

function asRecord(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" ? (v as Record<string, unknown>) : null;
}

function categoriesFromProgram(program: Record<string, unknown> | null): string[] {
  if (!program?.categories_json || typeof program.categories_json !== "object") return [];
  return Object.entries(program.categories_json as Record<string, unknown>)
    .filter(([, v]) => Boolean(v))
    .map(([k]) => k);
}

function fundingMetric(f: Record<string, unknown> | null | undefined): string {
  if (!f) return "—";
  const min = f.min_amount_cad;
  const max = f.max_amount_cad;
  const covMin = f.coverage_percent_min;
  const covMax = f.coverage_percent_max;
  const type = f.funding_type;
  const parts: string[] = [];
  if (typeof min === "number" && typeof max === "number") {
    parts.push(`$${min.toLocaleString()} – $${max.toLocaleString()}`);
  } else if (typeof max === "number") {
    parts.push(`Up to $${max.toLocaleString()}`);
  } else if (typeof min === "number") {
    parts.push(`From $${min.toLocaleString()}`);
  }
  if (typeof covMin === "number" && typeof covMax === "number") {
    parts.push(`${covMin}%–${covMax}% coverage`);
  } else if (typeof covMax === "number") {
    parts.push(`Up to ${covMax}% coverage`);
  }
  if (!parts.length && type && String(type).trim()) return String(type);
  return parts.length ? parts.join(" · ") : "—";
}

function confidenceLabel(q: Record<string, unknown> | null | undefined): string {
  if (!q || typeof q.overall_confidence !== "number") return "—";
  return `${Math.round(q.overall_confidence * 100)}%`;
}

function BulletList({ items, empty }: { items: unknown; empty: string }) {
  if (!Array.isArray(items) || !items.length) {
    return <p className="pds-muted">{empty}</p>;
  }
  return (
    <ul className="pds-list">
      {items.map((item, i) => (
        <li key={i}>{typeof item === "string" ? item : JSON.stringify(item)}</li>
      ))}
    </ul>
  );
}

function SubBlock({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="pds-sub">
      <h4 className="pds-sub__title">{title}</h4>
      {children}
    </div>
  );
}

function Metric({
  label,
  value,
  hint
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="pds-metric">
      <span className="pds-metric__label">{label}</span>
      <span className="pds-metric__value">{value}</span>
      {hint ? <span className="pds-metric__hint">{hint}</span> : null}
    </div>
  );
}

function ExtractedBody({
  data,
  program
}: {
  data: Record<string, unknown>;
  program: Record<string, unknown>;
}) {
  const identity = asRecord(data.program_identity);
  const metadata = asRecord(data.metadata);
  const eligibility = asRecord(data.eligibility);
  const funding = asRecord(data.funding);
  const application = asRecord(data.application);
  const timelines = asRecord(data.timelines);
  const contact = asRecord(data.contact);
  const resources = asRecord(data.resources);
  const quality = asRecord(data.extraction_quality);

  const overview =
    (identity?.program_summary as string | null | undefined)?.trim() ||
    (program.short_description as string | undefined)?.trim() ||
    "";

  const appStatus =
    (application?.application_status as string | undefined)?.trim() ||
    (program.application_status as string | undefined)?.trim() ||
    "";

  const deadline =
    (timelines?.application_deadline as string | undefined)?.trim() ||
    (program.intake_close_date as string | undefined)?.trim() ||
    "";

  const programOpen =
    (timelines?.program_open_date as string | undefined)?.trim() ||
    (program.intake_start_date as string | undefined)?.trim() ||
    "";

  return (
    <>
      <section className="pds-lead" aria-labelledby="pds-overview">
        <h3 id="pds-overview" className="pds-section-label">
          Overview
        </h3>
        <p className="pds-prose pds-prose--lead">{overview || "No overview was extracted from the website yet."}</p>
      </section>

      <section className="pds-metrics" aria-label="At a glance">
        <Metric label="Funding" value={fundingMetric(funding)} />
        <Metric
          label="Deadline"
          value={deadline ? deadline : "—"}
          hint={programOpen ? `Opens ${programOpen}` : undefined}
        />
        <Metric label="Application" value={appStatus || "—"} />
        <Metric label="Match confidence" value={confidenceLabel(quality)} />
      </section>

      <div className="pds-grid">
        {eligibility ? (
          <article className="pds-card">
            <h3 className="pds-card__title">Eligibility</h3>
            <SubBlock title="Who can apply">
              <BulletList items={eligibility.applicant_types} empty="Not specified on the page." />
            </SubBlock>
            <SubBlock title="Where">
              <BulletList items={eligibility.geographic_scope} empty="Not specified." />
            </SubBlock>
            <SubBlock title="Must have">
              <BulletList items={eligibility.required_criteria} empty="Not specified." />
            </SubBlock>
            <SubBlock title="Excluded">
              <BulletList items={eligibility.ineligible_criteria} empty="None listed." />
            </SubBlock>
          </article>
        ) : null}

        {funding ? (
          <article className="pds-card">
            <h3 className="pds-card__title">Funding</h3>
            <dl className="pds-kv">
              {funding.funding_type ? (
                <div className="pds-kv__row">
                  <dt>Type</dt>
                  <dd>{displayText(funding.funding_type as string)}</dd>
                </div>
              ) : null}
              {funding.non_repayable != null ? (
                <div className="pds-kv__row">
                  <dt>Non-repayable</dt>
                  <dd>{funding.non_repayable ? "Yes" : "No"}</dd>
                </div>
              ) : null}
            </dl>
            <SubBlock title="Eligible costs">
              <BulletList items={funding.eligible_costs} empty="Not specified." />
            </SubBlock>
            <SubBlock title="Ineligible costs">
              <BulletList items={funding.ineligible_costs} empty="Not specified." />
            </SubBlock>
          </article>
        ) : null}

        {application ? (
          <article className="pds-card pds-card--wide">
            <h3 className="pds-card__title">How to apply</h3>
            {application.application_url ? (
              <a
                className="pds-cta"
                href={String(application.application_url)}
                target="_blank"
                rel="noreferrer"
              >
                Open application
              </a>
            ) : null}
            <SubBlock title="Methods">
              <BulletList items={application.application_methods} empty="Not specified." />
            </SubBlock>
            <SubBlock title="Documents">
              <BulletList items={application.required_documents} empty="Not specified." />
            </SubBlock>
            <SubBlock title="Steps">
              <BulletList items={application.process_steps} empty="Not specified." />
            </SubBlock>
          </article>
        ) : null}

        {timelines ? (
          <article className="pds-card">
            <h3 className="pds-card__title">Important dates</h3>
            <dl className="pds-kv">
              <div className="pds-kv__row">
                <dt>Program open</dt>
                <dd>{displayText(timelines.program_open_date as string)}</dd>
              </div>
              <div className="pds-kv__row">
                <dt>Application deadline</dt>
                <dd>{displayText(timelines.application_deadline as string)}</dd>
              </div>
            </dl>
            <SubBlock title="Intake rounds">
              <BulletList items={timelines.intake_rounds} empty="Not specified." />
            </SubBlock>
          </article>
        ) : null}

        {contact ? (
          <article className="pds-card">
            <h3 className="pds-card__title">Contact</h3>
            <SubBlock title="Email">
              <BulletList items={contact.emails} empty="Not listed." />
            </SubBlock>
            <SubBlock title="Phone">
              <BulletList items={contact.phones} empty="Not listed." />
            </SubBlock>
            {contact.address_text ? (
              <p className="pds-prose">{displayText(contact.address_text as string)}</p>
            ) : null}
          </article>
        ) : null}

        {resources ? (
          <article className="pds-card pds-card--wide">
            <h3 className="pds-card__title">Resources & FAQ</h3>
            <SubBlock title="Downloads & links">
              <BulletList items={resources.downloads} empty="None extracted." />
            </SubBlock>
            <SubBlock title="FAQ highlights">
              <BulletList items={resources.faq_items} empty="None extracted." />
            </SubBlock>
          </article>
        ) : null}
      </div>

      {metadata ? (
        <section className="pds-meta" aria-label="Source page">
          <h3 className="pds-section-label">Analyzed page</h3>
          <p className="pds-meta__line">
            <span className="pds-muted">{displayText(metadata.content_type as string)}</span>
            {metadata.language ? (
              <span className="pds-meta__sep"> · {displayText(metadata.language as string)}</span>
            ) : null}
          </p>
          {metadata.page_title ? <p className="pds-prose pds-prose--small">{displayText(metadata.page_title as string)}</p> : null}
          {metadata.source_url ? (
            <a className="pds-link" href={String(metadata.source_url)} target="_blank" rel="noreferrer">
              {String(metadata.source_url)}
            </a>
          ) : null}
        </section>
      ) : null}

      {quality ? (
        <section className="pds-quality" aria-label="Extraction quality">
          <div className="pds-quality__head">
            <span className="pds-section-label">Extraction</span>
            <span className="pds-quality__badge">{confidenceLabel(quality)}</span>
          </div>
          {Boolean(quality.manual_review_recommended) || Boolean(quality.pdf_followup_needed) ? (
            <p className="pds-muted pds-prose--small">
              {quality.manual_review_recommended ? "Manual review suggested. " : ""}
              {quality.pdf_followup_needed ? "Check linked PDFs for full criteria." : ""}
            </p>
          ) : null}
          <SubBlock title="Warnings">
            <BulletList items={quality.warnings} empty="No warnings." />
          </SubBlock>
        </section>
      ) : null}
    </>
  );
}

function RegistryRecord({ program }: { program: Record<string, unknown> }) {
  const categories = categoriesFromProgram(program);
  return (
    <details className="pds-registry">
      <summary className="pds-registry__summary">
        <span className="pds-registry__summary-title">Innovation Canada registry</span>
        <span className="pds-registry__summary-hint">Official listing fields</span>
      </summary>
      <div className="pds-registry__body">
        <p className="pds-prose">{displayText(program.short_description as string)}</p>
        {categories.length ? (
          <div className="pds-tags">
            {categories.map((c) => (
              <span key={c} className="pds-tag">
                {c}
              </span>
            ))}
          </div>
        ) : null}
        <dl className="pds-kv pds-kv--dense">
          <div className="pds-kv__row">
            <dt>Floor / ceiling</dt>
            <dd>
              {displayText((program.floor_formatted as string) || "")} /{" "}
              {displayText((program.ceiling_formatted as string) || "")}
            </dd>
          </div>
          <div className="pds-kv__row">
            <dt>Repayable</dt>
            <dd>{displayText(program.repayable as string)}</dd>
          </div>
          <div className="pds-kv__row">
            <dt>Intake</dt>
            <dd>{displayText(program.intake as string)}</dd>
          </div>
          <div className="pds-kv__row">
            <dt>Intake method</dt>
            <dd>{displayText(program.intake_method as string)}</dd>
          </div>
          <div className="pds-kv__row">
            <dt>Intake window</dt>
            <dd>
              {displayText(program.intake_start_date as string)} → {displayText(program.intake_close_date as string)}
            </dd>
          </div>
          <div className="pds-kv__row">
            <dt>Program closes</dt>
            <dd>{displayText(program.program_close_date as string)}</dd>
          </div>
        </dl>
        <h4 className="pds-sub__title">Long description</h4>
        <p className="pds-prose">{displayText(program.long_description as string)}</p>
        {program.scope_plain ? (
          <>
            <h4 className="pds-sub__title">Scope</h4>
            <p className="pds-prose">{displayText(program.scope_plain as string)}</p>
          </>
        ) : null}
        <h4 className="pds-sub__title">How it works</h4>
        <p className="pds-prose">{displayText(program.how_it_works_plain as string)}</p>
        {program.organization_url ? (
          <a className="pds-link" href={String(program.organization_url)} target="_blank" rel="noreferrer">
            Program URL (registry)
          </a>
        ) : null}
      </div>
    </details>
  );
}

export function ProgramDetailsSheet({
  open,
  phase,
  titleFallback,
  program,
  historical,
  websiteExtracted,
  websiteMeta,
  errorMessage,
  onClose
}: ProgramDetailsSheetProps) {
  if (!open) return null;

  const extracted = asRecord(websiteExtracted);
  const identity = extracted ? asRecord(extracted.program_identity) : null;

  const icTitle = (program?.title_en as string | undefined)?.trim() || "";
  const displayTitle = (identity?.program_name as string | undefined)?.trim() || icTitle || titleFallback || "Program";
  const displayOrg =
    (identity?.organization_name as string | undefined)?.trim() ||
    (program?.organization as string | undefined)?.trim() ||
    "";

  const categoryChip = (identity?.program_category as string | undefined)?.trim();
  const programStatusIc = (program?.program_status as string | undefined)?.trim();
  const appStatusIc = (program?.application_status as string | undefined)?.trim();

  const hasExtractedNarrative =
    extracted &&
    (identity ||
      extracted.eligibility ||
      extracted.funding ||
      extracted.application ||
      extracted.timelines ||
      extracted.contact ||
      extracted.resources ||
      extracted.metadata ||
      extracted.extraction_quality);

  const firstRef = historical[0]?.refNumber;
  const pastLink = firstRef
    ? `https://search.open.canada.ca/grants/?sort=agreement_start_date+desc&page=1&search_text=%22${encodeURIComponent(firstRef)}%22`
    : "";

  return (
    <div className="pds-backdrop" role="presentation" onClick={onClose}>
      <div
        className="pds-shell"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pds-title"
        aria-busy={phase === "loading" || phase === "extracting"}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="pds-shell__grab" aria-hidden />

        <div className="pds-shell__scroll">
          <header className="pds-hero">
            <div className="pds-hero__mesh" aria-hidden />
            <p className="pds-hero__eyebrow">Website profile</p>
            <h2 id="pds-title" className="pds-hero__title">
              {displayTitle}
            </h2>
            {displayOrg ? <p className="pds-hero__org">{displayOrg}</p> : null}
            <div className="pds-hero__tags">
              {categoryChip ? <span className="pds-pill pds-pill--mint">{categoryChip}</span> : null}
              {programStatusIc ? <span className="pds-pill">{programStatusIc}</span> : null}
              {appStatusIc ? <span className="pds-pill pds-pill--sky">{appStatusIc}</span> : null}
            </div>
          </header>

          {(phase === "loading" || phase === "extracting") && (
            <div className="pds-loading" aria-live="polite">
              <div className="pds-loading__ring" aria-hidden />
              <p className="pds-loading__text">{phase === "loading" ? "Loading…" : "Extracting from the program website…"}</p>
              <p className="pds-loading__hint">
                {phase === "extracting" ? "First-time analysis may take a few minutes." : null}
              </p>
            </div>
          )}

          {phase === "error" && (
            <div className="pds-banner pds-banner--err" role="alert">
              <p className="pds-banner__t">Error</p>
              <p className="pds-banner__b">{errorMessage || "Unable to load details."}</p>
            </div>
          )}

          {(phase === "ready" || (phase === "error" && program)) && program ? (
            <>
              {websiteMeta?.finalUrl || websiteMeta?.updatedAt || websiteMeta?.modelName ? (
                <div className="pds-strip">
                  {websiteMeta.finalUrl ? (
                    <a className="pds-strip__link" href={websiteMeta.finalUrl} target="_blank" rel="noreferrer">
                      Crawled URL
                    </a>
                  ) : null}
                  {websiteMeta.updatedAt ? (
                    <span className="pds-strip__meta">Updated {formatIsoDate(websiteMeta.updatedAt)}</span>
                  ) : null}
                  {websiteMeta.modelName ? (
                    <span className="pds-strip__meta">{websiteMeta.modelName}</span>
                  ) : null}
                </div>
              ) : null}

              {phase === "error" && websiteMeta?.error ? (
                <div className="pds-banner pds-banner--warn">
                  <p className="pds-banner__t">Website extraction</p>
                  <p className="pds-banner__b">{websiteMeta.error}</p>
                </div>
              ) : null}

              {extracted && hasExtractedNarrative ? (
                <ExtractedBody data={extracted} program={program} />
              ) : (
                <section className="pds-empty">
                  <p className="pds-empty__title">No structured website data yet</p>
                  <p className="pds-muted">
                    {websiteMeta?.status === "success"
                      ? "The crawl completed but returned little structured content. Use the registry section below."
                      : "Run extraction from the program card, or open the registry record for official fields."}
                  </p>
                </section>
              )}

              <RegistryRecord program={program} />

              {historical.length ? (
                <section className="pds-past">
                  <h3 className="pds-section-label">Related past grants</h3>
                  <p className="pds-muted">
                    {historical.length} linked agreement{historical.length === 1 ? "" : "s"}.
                  </p>
                  {pastLink ? (
                    <a className="pds-link" href={pastLink} target="_blank" rel="noreferrer">
                      Search on Open Government
                    </a>
                  ) : null}
                </section>
              ) : null}
            </>
          ) : null}
        </div>

        <footer className="pds-footer">
          <button type="button" className="pds-done" onClick={onClose}>
            Done
          </button>
        </footer>
      </div>
    </div>
  );
}
