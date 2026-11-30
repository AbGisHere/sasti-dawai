# Sasti Dawai (सस्ती दवाई)

**Upload a prescription. Get the exact same medicines as cheaper Jan Aushadhi generics, a clear daily schedule, and the rupees you save, with a human confirming every step.**

[🌐 Live demo](https://sastidawai.abgupta.me) · [📄 Idea brief](IDEA_BRIEF.md) · [🏗️ Build summary](BUILD_SUMMARY.md) · [🛡️ Safety](docs/SAFETY.md) · [🔒 Privacy](docs/PRIVACY.md)

Built for the Techfest IIT Bombay "Campus to Cloud" hackathon (AWS). Running live on AWS in Mumbai (`ap-south-1`).
Fallback URL: https://main.d2x27wsv936qyj.amplifyapp.com

## The problem

Millions of Indians, especially older people with long-term conditions (blood pressure, diabetes, cholesterol), buy
branded medicines every month. The government's Pradhan Mantri Bhartiya Janaushadhi Pariyojana (PMBJP) sells the
same salts at Jan Aushadhi Kendras, typically at a fraction of the price (often 50 to 90 percent cheaper). Yet most
families never switch:

- Prescriptions are handwritten, abbreviated shorthand (`1-0-1`, `BD`, `AC`, "khane ke baad") that is hard to read.
- Brand names hide the salt, and "Telma", "Telma-H" and "Telma-AM" are *different* medicines.
- Nobody tells them which Jan Aushadhi product is the **exact** equivalent, and wrong guesses are dangerous.
- Out-of-pocket medicine spending is a large share of health expenditure for Indian households.

## What it does

1. Take a photo (or PDF) of a prescription.
2. Sasti Dawai reads it, understands the dosing shorthand, and identifies each brand's exact salt composition.
3. For every medicine it either finds the **exact** Jan Aushadhi equivalent (every salt, every strength, same dosage
   form and release type) or honestly says **"continue as prescribed"**.
4. You see a schedule grouped by time of day, monthly and yearly savings, and warnings.
5. You can edit, add or remove any medicine (with autocomplete over 245k brands) and re-check. A large-font
   "Show at pharmacy counter" view makes it easy to ask for the right product.

Example: a prescription with brands **A, B, C, D** becomes **E, F, C, D**: A and B have exact Jan Aushadhi matches,
while C and D have none, so they stay exactly as prescribed.

Real example (synthetic prescription): *Telma 40* (Rs 245 for 30 tablets) maps to *Telmisartan 40 mg* from Jan Aushadhi
(Rs 12.38 for 10 tablets). A sample BP + diabetes + cholesterol prescription saves about **Rs 458 per month
(roughly Rs 5,500 per year)**.

It never changes dose, timing or duration, and always shows: *"Same medicine, different brand. Confirm with your
doctor or pharmacist before switching. This is not medical advice."*

## Screenshots

<!-- TODO: add screenshots to docs/screenshots/ and link them here
  - landing page
  - result: schedule + savings
  - edit/add medicine with autocomplete
  - "Show at pharmacy counter" view
-->

## Architecture

```
 Browser (React SPA on Amplify Hosting, mobile-first)
   │
   ├─ POST /upload ──► API Gateway (HTTP API) ──► UploadFunction ──► presigned S3 URL
   ├─ PUT file ───────────────────────────────────────────────────► S3 uploads (SSE, 1-day expiry)
   │
   ├─ POST /process {s3_key} ─► ProcessFunction
   │      1. OCR           Amazon Textract (sync; async S3 job for multi-page PDFs)
   │      2. Parse         deterministic Rx rule parser (1-0-1, BD, AC/PC, Hindi phrases, geometry linking)
   │      3. Transcribe    Gemini flash-lite ONLY for unreadable lines / low-confidence handwriting (capped at medium)
   │      4. Identify      DynamoDB BrandsTable: brand -> exact salt composition (variant-aware)
   │      5. Match         DynamoDB GenericsTable: composition SIGNATURE -> exact PMBJP product (GetItem/Query)
   │      6. Schedule      deterministic timing normaliser + savings + warnings
   │
   ├─ GET  /suggest?q= ─► SuggestFunction ─► brand autocomplete (in-memory family list)
   └─ POST /match ──────► MatchFunction ───► re-run steps 4-6 on user-corrected medicines
                              └─► CorrectionsTable (anonymous, TTL 180 days)

 Secrets: SSM Parameter Store SecureString (KMS).  Logs: CloudWatch (never prescription content).
 Roadmap: WhatsApp bot (webhook + worker stubs and dedupe table already exist).
```

## AWS services

| Service | Used for | Why |
|---|---|---|
| Amazon S3 | Temporary prescription uploads via presigned PUT, SSE, 1-day lifecycle | Browser uploads straight to S3 (no Lambda payload limits); data auto-deletes |
| AWS Lambda (Python 3.12, arm64) | Upload, process, suggest, match (+ webhook/worker stubs) | No servers, pay per call, cheaper on Graviton |
| Amazon API Gateway (HTTP API) | Public REST endpoints, CORS restricted to the app origin | Low cost, low latency |
| Amazon Textract | OCR of printed and handwritten prescriptions (sync + async) | Managed, India-region OCR with line geometry we use for dose linking |
| Amazon DynamoDB (on-demand) | Brands (245,366 variants), generics keyed by composition signature, corrections (TTL), WhatsApp dedupe | Key lookups instead of scans; zero idle cost |
| SSM Parameter Store + KMS | Gemini API key as SecureString | Secret never in git or env files |
| AWS Amplify Hosting + ACM | React/Vite/Tailwind SPA on custom domain with certificate | Simple global static hosting with HTTPS |
| Amazon CloudWatch Logs | Operational logs (counts and step names only) | Debugging without storing patient data |
| AWS IAM | One least-privilege role per function | Blast-radius control |
| AWS SAM (CloudFormation) | Infrastructure as code, one-command deploy | Reproducible |
| AWS Budgets | $5 cost alert | Cost safety |
| Amazon Bedrock (wired, inactive) | `LLM_PROVIDER=bedrock` alternate transcriber (Nova) | Keeps an all-AWS option |

See [BUILD_SUMMARY.md](BUILD_SUMMARY.md) for the reasoning.

## Safety guardrails (summary)

Full detail and test locations: [docs/SAFETY.md](docs/SAFETY.md).

- **AI reads, verified data decides, human confirms.** Gemini only transcribes text; it never decides composition or substitutions.
- Exact match only: every salt, every strength, same form and release type (SR/ER/DR) must be identical.
- No 40 mg to 2 x 20 mg. Never cross salts, strengths or forms.
- Variant-aware: Telma, Telma-H and Telma-AM are distinct. Fuzzy matching never absorbs a suffix.
- No substitution when extraction or composition confidence is low. About 26k truncated and about 8k name/composition-mismatched dataset rows are flagged and never substituted.
- No exact match means "continue as prescribed". Dose, timing and duration are never altered.
- Why: the RxScribe Bench paper (arXiv 2609.13280) reports that the best vision-language models get only about 47 to 58 percent of medicine fields right on Indian prescriptions and hallucinate 9 to 16 percent. We also tested AI composition guessing; Gemini invented a composition for a made-up brand ("Zyntrol"), so it was turned off.
- 351 pytest tests enforce these rules.

## Quick start

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                                   # 351 tests, no AWS needed

# Offline run on a saved OCR output (seed data, deterministic)
.venv/bin/python -m pipeline.cli --ocr-json tests/fixtures/rx_sample_3.ocr.json
# Same, with the full datasets (see "Data" below)
.venv/bin/python -m pipeline.cli --ocr-json tests/fixtures/rx_sample_3.ocr.json --real-data

# Frontend with a mocked API
cd frontend && npm install && npm run dev:mock
```

CLI flags: `--real-data` (use `data/build/*.json`), `--no-llm`, `--json` (web JSON), `--whatsapp` (text reply).
Running the CLI on a real file (`python -m pipeline.cli file.pdf`) calls Textract and needs AWS credentials.

## Data

The full datasets are **not** in this repository (`data/raw` and `data/build` are gitignored). `data/seed/` holds
small synthetic files so tests and demos run offline. See [docs/DATA.md](docs/DATA.md).

```bash
# local indexes
.venv/bin/python scripts/load_brands.py   data/raw/brands/az_medicines.csv      --local data/build/brands.json
.venv/bin/python scripts/load_generics.py data/raw/pmbjp/pmbjp_products.csv     --local data/build/generics.json
# DynamoDB (writes to AWS)
.venv/bin/python scripts/load_brands.py   <file> --table <BrandsTableName>
.venv/bin/python scripts/load_generics.py <file> --table <GenericsTableName>
```

## API

| Route | Purpose |
|---|---|
| `POST /upload` | Returns a presigned S3 PUT URL and key |
| `POST /process` | `{s3_key}` runs the full pipeline and returns the result JSON |
| `GET /suggest?q=&limit=` | Brand autocomplete (q 2+ chars, limit default 8, max 15). Prefix matches first, then typo-tolerant; marketed, unflagged variants rank first; `composition` omitted for untrustworthy rows |
| `POST /match` | `{medicines: [...], corrections?: [...]}` (max 30 medicines, strings up to 200 chars). Same guardrails and result JSON as `/process`. `source: "user"` counts as patient-confirmed for the extraction-confidence check only; composition must still resolve from the dataset |
| `GET/POST /webhook` | WhatsApp stub (roadmap) |

Corrections are logged anonymously (see [docs/PRIVACY.md](docs/PRIVACY.md)).

## Deploy

Creates billable AWS resources (all within Free Tier at demo volume).

```bash
brew install aws-sam-cli awscli && aws configure            # region ap-south-1

# Gemini key into SSM (read -s keeps it out of shell history)
read -s GEMINI_KEY
aws ssm put-parameter --name /sasti-dawai/gemini-api-key --type SecureString --value "$GEMINI_KEY" --region ap-south-1
unset GEMINI_KEY

sam build                      # uses ./Makefile: bundles functions/<name>/app.py + pipeline/ + arm64 wheels
sam deploy --guided            # set AllowedOrigin to the web app origin; note the ApiUrl output
```

Template parameters: `StageName`, `LlmProvider` (gemini|bedrock), `GeminiModel`, `GeminiKeyParam`, `BedrockModelId`,
`BedrockRegion`, `WhatsAppParamPrefix`, `AllowedOrigin`. Then load the data into the tables (above).

Frontend (Amplify manual deploy):

```bash
cd frontend
echo "VITE_API_URL=<ApiUrl output>" > .env.production     # see .env.example
npm run build && (cd dist && zip -r ../dist.zip .)
# Amplify console > app > Deploy updates (manual deployment) > upload dist.zip
# Custom domain: Amplify > Domain management (ACM certificate is provisioned by Amplify)
```

## Project structure

```
template.yaml            AWS SAM template (S3, DynamoDB, Lambda, HTTP API, IAM)
Makefile                 SAM build helper (bundles pipeline/ into each function, arm64 wheels)
functions/               Lambda handlers: upload, process, suggest, match, webhook, worker
pipeline/                Core logic (pure Python, unit-tested)
  ocr.py                 Textract (sync + async) -> lines with geometry
  parser.py              Rx shorthand parser (1-0-1, OD/BD/TDS, AC/PC, Hindi, dose-line linking)
  extract.py, vision.py  Orchestration of parser + Gemini transcribe-only fallbacks
  llm.py                 Gemini / Bedrock transcription clients
  composition.py         Brand -> exact composition, variant-aware confidence ladder
  matcher.py             Composition signature -> exact Jan Aushadhi product
  normalise.py           Salt/strength/form normalisation and composition_signature
  timing.py              Deterministic dose timing -> schedule
  suggest.py, match_request.py, corrections.py   Edit flow support
  repository.py          Brand/generic lookups (DynamoDB or local JSON)
  core.py, cli.py, formatters.py, models.py
scripts/                 Dataset loaders and synthetic sample generator
frontend/                React + Vite + Tailwind SPA (Landing, Progress, Result, MedEditor, Counter)
data/seed/               Small synthetic seed data (full datasets are gitignored)
tests/                   351 pytest tests + synthetic prescription fixtures
docs/                    ARCHITECTURE, SAFETY, PRIVACY, DATA
```

## Roadmap

- WhatsApp bot (webhook, worker and dedupe table already exist)
- Hindi and regional-language replies with Amazon Translate
- Nearest Jan Aushadhi Kendra with Amazon Location Service
- Pharmacist mode (bulk check, print-ready counter slip)
- Use the anonymous corrections table to build an OCR-misread alias table

## Disclaimer

Sasti Dawai is an informational tool, not medical advice. Generic suggestions are matched by composition, strength
and form and may contain errors. OCR can misread handwriting. Always confirm every substitution and the dosing
schedule with your doctor or pharmacist before changing any medicine.

## License

[MIT](LICENSE) © 2026 Abhinav Gupta. See also [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## Acknowledgements

- Jan Aushadhi product list: Pharmaceuticals & Medical Devices Bureau of India, PMBJP (official product list).
- "A-Z Medicine Dataset of India" on Kaggle by Shudhanshu Singh (brand names, compositions).
- RxScribe Bench (arXiv 2609.13280) for evidence on vision-language model limits on Indian prescriptions.
- Techfest IIT Bombay and AWS for the "Campus to Cloud" hackathon.
