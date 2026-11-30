# Build Summary: AWS services and why

**Live on AWS (ap-south-1, Mumbai):** https://sastidawai.abgupta.me · API base `https://okarxuzju9.execute-api.ap-south-1.amazonaws.com/dev`
Fallback frontend: https://main.d2x27wsv936qyj.amplifyapp.com

## Services used

| Service | What we use it for | Why this one |
|---|---|---|
| **Amazon S3** | Prescription uploads; presigned PUT; SSE; lifecycle deletes objects after 1 day | Browser uploads directly (no API payload limit, no Lambda in the data path); auto-deletion supports privacy |
| **AWS Lambda** (Python 3.12, arm64) | `upload`, `process`, `suggest`, `match`; `webhook` and `worker` stubs for future WhatsApp | Spiky, low-volume traffic fits pay-per-call; Graviton is cheaper and faster per rupee |
| **Amazon API Gateway** (HTTP API) | `/upload`, `/process`, `/suggest`, `/match`, `/webhook`; CORS restricted to the app origin | Cheapest managed front door; native Lambda integration |
| **Amazon Textract** | OCR: synchronous for images and one-page PDFs, asynchronous S3 job for multi-page PDFs | Managed OCR with line geometry that our parser uses to link dose lines to medicines; no model hosting |
| **Amazon DynamoDB** (on-demand) | BrandsTable (245,366 brand variants), GenericsTable (1,815 Jan Aushadhi products keyed by composition signature), CorrectionsTable (TTL), WhatsApp dedupe table | Matching is a key lookup: composition signature gives GetItem/Query, never Scan. On-demand means no capacity planning and near-zero idle cost |
| **SSM Parameter Store** (SecureString, KMS) | Gemini API key | Secret kept out of git, env files and the template; fetched at runtime |
| **AWS Amplify Hosting + ACM** | React + Vite + Tailwind SPA, custom domain and certificate | Fast static hosting with HTTPS in a few steps |
| **Amazon CloudWatch Logs** | Operational logs | Counts and step names only; prescription content is never logged |
| **AWS IAM** | One least-privilege role per function | Each function gets only the tables, bucket prefix and actions it needs |
| **AWS SAM** (CloudFormation) | Infrastructure as code for the whole backend | Reproducible; a reviewer can read `template.yaml` |
| **AWS Budgets** | $5 alert | Cost guard rail |
| **Amazon Bedrock** (wired, not active) | Alternate transcriber via `LLM_PROVIDER=bedrock` (Nova) | Lets the system run fully inside AWS; kept off because Gemini flash-lite was already integrated and tested for transcription |

## Architecture

```
 Browser (Amplify SPA) ──POST /upload──► API GW ──► UploadFunction ──► presigned URL
        │ PUT file ───────────────────────────────────────────────► S3 (SSE, 1-day expiry)
        │
        ├─POST /process─► ProcessFunction ─► S3 GetObject ─► Textract (sync | async)
        │                      │ rule parser ─► (unreadable lines / low-confidence handwriting) ─► Gemini transcribe-only
        │                      ├─► DynamoDB Brands   (brand -> composition)
        │                      ├─► DynamoDB Generics (signature -> Jan Aushadhi product)
        │                      └─► schedule + savings + warnings (JSON)
        ├─GET /suggest──► SuggestFunction (autocomplete over 245k brands)
        └─POST /match───► MatchFunction ──► same guardrails; logs anonymous corrections ─► DynamoDB Corrections (TTL)
 SSM SecureString (Gemini key) · CloudWatch Logs · IAM per function
```

## Request flow

1. SPA calls `POST /upload`; Lambda returns a presigned PUT URL; the browser uploads straight to S3.
2. SPA calls `POST /process` with the object key. The function runs Textract, the rule parser, optional Gemini transcription, composition lookup, exact generic match, timing normalisation and savings, and returns JSON.
3. The user can edit, add or remove medicines (`GET /suggest`), then `POST /match` re-runs identification and matching with the same rules, without re-uploading.

## Design decisions

- **DynamoDB with a signature key.** The matcher normalises each composition into a canonical signature; the generics table is keyed by it, so exact equivalence is a single `GetItem` or `Query`, not a search. Brands are keyed by family so variants come back in one `Query`.
- **On-demand capacity.** Bulk-loading about 250k rows costs cents; idle cost is zero; no tuning.
- **Presigned uploads.** Files never pass through API Gateway or Lambda, avoiding payload limits and cost, and S3 enforces encryption and expiry.
- **arm64 Lambda.** Lower cost per invocation; all dependencies have arm64 wheels (bundled via the Makefile).
- **29-second API limit.** HTTP API integrations time out near 30 s, so `/process` has a 29 s function timeout and a time budget: LLM fallbacks run only when needed and are skipped if time is short. Multi-page PDFs use asynchronous Textract (S3 job) and polling inside that budget.
- **Least privilege.** Each function role is scoped to its own resources; the Gemini key is readable only by the functions that need it.
- **Deterministic core.** Everything that decides money or safety (parsing, signatures, matching, timing, savings) is plain, unit-tested Python (351 tests), not a model.
- **SAM.** One template, one `sam build && sam deploy`.

## Security and privacy

- S3 private, encrypted, objects expire after 1 day; presigned URLs are short-lived.
- No patient data stored; logs hold counts and step names only.
- Only the single medicine line text plus corrected brand is logged for corrections, anonymously, with a 180-day TTL.
- CORS limited to the app origin; secrets in SSM SecureString with KMS.
- Details: [docs/PRIVACY.md](https://github.com/AbGisHere/sasti-dawai/blob/main/docs/PRIVACY.md), [docs/SAFETY.md](https://github.com/AbGisHere/sasti-dawai/blob/main/docs/SAFETY.md).

## Cost

Comfortably inside AWS Free Tier plus hackathon credits at demo volume. Textract is the main per-page cost; DynamoDB, Lambda, API Gateway and S3 are negligible at this scale. An AWS Budgets alert at $5 protects against surprises.

## Non-AWS components and why

- **Google Gemini (`gemini-flash-lite-latest`)** for transcription only: fast and cheap, and good at reading handwriting where Textract confidence is low. Prompts are transcribe-only, results are capped at medium confidence, and vision-read names not found in Textract text are marked low and never substituted. The Bedrock path (Nova) is implemented as a drop-in alternative.
- **Datasets:** Kaggle "A-Z Medicine Dataset of India" (brands) and the official PMBJP product list (generics). See [docs/DATA.md](https://github.com/AbGisHere/sasti-dawai/blob/main/docs/DATA.md).
- **Frontend:** React, Vite, Tailwind, Atkinson Hyperlegible font.

## What we would do next on AWS

- WhatsApp bot with the existing webhook/worker stubs and dedupe table.
- Amazon Translate for Hindi and regional replies.
- Amazon Location Service for the nearest Jan Aushadhi Kendra.
- Move transcription to Bedrock to keep all data inside AWS; CloudWatch dashboards and alarms; WAF and API throttling for production.
