# Grant Finder — Innovation Canada programs & historical grants

Hybrid search over **live Innovation Canada programs** (synced from the public portal) and **federal proactive disclosure** grant/contribution records, with optional **semantic ranking** (OpenAI embeddings) and **embedding-based links** between current programs and past awards.

| Layer | Role |
|--------|------|
| `src/publicus_ic_sync/` | Python worker: load IC seed workbook, browser-backed API sync, serving views, embeddings, optional website crawl |
| `web/` | Next.js UI and API (`DATABASE_URL`, embeddings at query time) |

Datasets are **not** committed to this repository. Download them from Open Government (see below) into `Datasets/` or point the worker at a file path.

---

## Prerequisites

- **Python** 3.10+
- **Node.js** 20+ (for `web/`)
- **PostgreSQL** 14+ with the **[pgvector](https://github.com/pgvector/pgvector)** extension installed on the server
- **OpenAI API key** for `embed`, `build-links`, runtime search embeddings, and optional `crawl-websites`

---

## 1. Obtain datasets

### A. `grants.csv` — Proactive Disclosure (Grants and Contributions)

Official dataset: **[Proactive Disclosure — Grants and Contributions](https://open.canada.ca/data/en/dataset/432527ab-7aac-45b5-81d6-7597107a7013)** (Treasury Board of Canada Secretariat).

1. Open the dataset page → **Data and Resources**.
2. Download the consolidated CSV (resource name is typically **`grants.csv`**). The file is large (multi‑GB); use a stable connection.
3. Save as:

   `Datasets/grants.csv`

Schema and field definitions are linked from the same dataset page (data dictionary / JSON schema).

### B. `ic_programs_and_services__ic_programmes_et_services_2025_07.xlsx` — Innovation Canada seed list

Official resource: **Business Benefits Finder** → **IC Programs and Services (2025 July)** (XLSX).

- Dataset: [Business Benefits Finder](https://open.canada.ca/data/en/dataset/4e75337e-70d0-4ed7-92d1-3b85192ec6b1)
- Direct download (as of publication):  
  `https://open.canada.ca/data/dataset/4e75337e-70d0-4ed7-92d1-3b85192ec6b1/resource/d07f854d-1cac-4f18-b4f4-5b3c4c7ffa21/download/ic_programs_and_services__ic_programmes_et_services_2025_07.xlsx`

Save as:

`Datasets/ic_programs_and_services__ic_programmes_et_services_2025_07.xlsx`

Other dated releases from the same dataset page work if you set `IC_PROGRAMS_DATASET` to the downloaded path.

---

## 2. PostgreSQL database

Create a database and role (example; adjust names/passwords):

```sql
CREATE USER publicus_grants_user WITH PASSWORD 'your_password';
CREATE DATABASE publicus_grants OWNER publicus_grants_user;
```

Connect as a superuser (or a role that can create extensions) and run the base schema:

```bash
export DATABASE_URL="postgresql://publicus_grants_user:your_password@localhost:5432/publicus_grants"
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f sql/grants_schema.sql
```

### Load `grants.csv`

The CSV header must match the columns created in `sql/grants_schema.sql`. From the project root, using a client-side copy (works for large files):

```bash
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -c "TRUNCATE public.grants;"
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -c "\\copy public.grants FROM 'Datasets/grants.csv' WITH (FORMAT csv, HEADER true, NULL '');"
```

Use forward slashes or escaped paths on Windows. If `\copy` fails on date/number fields, fix NULL/empty handling or load via a staging table; the published CSV generally loads with `NULL ''`.

---

## 3. Python worker

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
```

Configure database and API keys. Copy `.env.example` to `.env`, set `IC_PROGRAMS_PGPASSWORD` and `OPEN_API_KEY`, or export variables in your shell.

Run the pipeline in order:

| Step | Command | Purpose |
|------|---------|---------|
| 1 | `PYTHONPATH=src python -m publicus_ic_sync --workspace-root "$(pwd)" sync` | Import workbook seed, discover `dov_id`s from Innovation Canada, fetch program details into `public.ic_*` tables |
| 2 | `PYTHONPATH=src python -m publicus_ic_sync --workspace-root "$(pwd)" prepare-serving` | Build `grants_latest`, `grants_clean`, `grants_search_docs` |
| 3 | `PYTHONPATH=src python -m publicus_ic_sync --workspace-root "$(pwd)" embed` | Create/update `search_embeddings` (programs + historical grants slice); requires pgvector |
| 4 | `PYTHONPATH=src python -m publicus_ic_sync --workspace-root "$(pwd)" build-links` | Build `program_links` between live programs and historical grants |

Optional:

- **`crawl-websites`** — crawl organization URLs and fill `ic_program_url_extractions` / `ic_program_website_profiles` (see `--help` and env vars in code).
- **`purge-grant-embeddings`** — trim grant vectors outside the MVP slice (`HISTORICAL_EMBED_LIMIT`, default 20000).

---

## 4. Web application (`web/`)

```bash
cd web
cp .env.example .env
# Set DATABASE_URL to the same Postgres as the worker. Use PGSSL=false for local dev without SSL.
```

```bash
npm install
npm run dev
# default: http://localhost:3000 — use e.g. npm run dev -- --port 3005
```

Required environment variables:

| Variable | Purpose |
|----------|---------|
| `DATABASE_URL` | PostgreSQL connection string (must include IC + grants + embedding tables after the steps above) |
| `OPEN_API_KEY` | OpenAI key for query embeddings in search |
| `OPENAI_EMBEDDING_MODEL` | Optional; default `text-embedding-3-small` |
| `PGSSL` | Set `false` for local/no SSL |

Production:

```bash
npm run build && npm start
```

---

## 5. End-to-end checklist (reproducible)

1. Install Postgres **with pgvector**.
2. Download **`grants.csv`** and the **IC Programs and Services (2025 July)** XLSX into `Datasets/` (or configure `IC_PROGRAMS_DATASET`).
3. Run `sql/grants_schema.sql`, then **TRUNCATE** + **`\copy`** `public.grants`.
4. Run Python **`sync`** → **`prepare-serving`** → **`embed`** → **`build-links`** with `OPEN_API_KEY` set.
5. Point **`web/.env`** `DATABASE_URL` at the same database; run **`npm run dev`**.

---

## Licence

Government datasets are subject to the [Open Government Licence – Canada](https://open.canada.ca/en/open-government-licence-canada). This software is provided as-is; add your own licence file if you distribute the code.
