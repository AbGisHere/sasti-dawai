# Sasti Dawai

Upload a prescription (PDF or photo) on the web app or WhatsApp and get the same
medicines as cheaper Jan Aushadhi generics, a daily dose schedule, and the money saved.
Built for Techfest IIT Bombay "Campus to Cloud" (AWS).

## Architecture

```
 Web app (Amplify) ──POST /upload──► API Gateway (HTTP API) ──► UploadFunction ──► presigned URL
        │                                                                              │
        └──────────── PUT file directly ───────────────────────────────────────► S3 uploads bucket (1-day expiry)
        │
        └──POST /process {s3_key}──► API Gateway ──► ProcessFunction
                                                         │  S3 GetObject
                                                         ├─► Textract (OCR)
                                                         ├─► rule parser ──(low confidence)──► Gemini / Bedrock Nova
                                                         ├─► DynamoDB BrandsTable  (brand -> salt)
                                                         ├─► DynamoDB GenericsTable (salt+strength -> Jan Aushadhi product)
                                                         └─► schedule + savings -> JSON response

 WhatsApp ──► GET/POST /webhook ──► WebhookFunction ──(dedupe: WaMessagesTable)──► async invoke
                                                                                      │
                                                          WhatsAppWorkerFunction ◄────┘ (same pipeline, replies via Graph API)

 Secrets (Gemini key, WhatsApp tokens): SSM Parameter Store SecureString.  Logs/metrics: CloudWatch.
```

## AWS services and why

| Service | Role |
|---|---|
| S3 | Temporary prescription storage; browser uploads straight via presigned PUT; auto-delete after 1 day, private, encrypted |
| Lambda (Python 3.12, arm64) | Upload, process, WhatsApp webhook and worker functions; no servers, pay per call |
| API Gateway HTTP API | Cheap, low-latency public REST endpoints with CORS |
| DynamoDB (on-demand) | Brand->salt and salt->generic lookups (~250k rows), WhatsApp message dedupe with TTL |
| Textract | OCR of printed and handwritten prescriptions (DetectDocumentText) |
| SSM Parameter Store | Encrypted secrets (Gemini key, WhatsApp tokens) outside git and env files |
| Bedrock (optional) | Nova model as the LLM fallback instead of Gemini, staying fully inside AWS |
| Amplify | Hosting the web front end |
| CloudWatch | Logs and metrics (prescription content is never logged) |
| Translate / Location (later) | Hindi/regional output; finding the nearest Jan Aushadhi Kendra |

## Setup

```bash
brew install aws-sam-cli awscli
aws configure                      # IAM user/role with deploy rights; region e.g. ap-south-1
python3.12 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

### Gemini key (never commit it)

```bash
aws ssm put-parameter --name /sasti-dawai/gemini-api-key \
  --type SecureString --value 'YOUR_KEY'
```

## Load data (placeholders, scripts land in `scripts/`)

```bash
python scripts/load_brands.py   --local            # build local lookup files, no AWS
python scripts/load_generics.py --local
python scripts/load_brands.py   --table <BrandsTableName>     # ask before running: writes to AWS
python scripts/load_generics.py --table <GenericsTableName>
```

## Deploy (ask before running: creates billable AWS resources)

```bash
sam build            # uses ./Makefile: bundles functions/<name>/app.py + pipeline/ + arm64 wheels
sam deploy --guided  # set AllowedOrigin to the web app origin; note the ApiUrl output
```

Parameters: `StageName`, `LlmProvider` (gemini|bedrock), `GeminiModel`, `GeminiKeyParam`,
`BedrockModelId`, `BedrockRegion`, `WhatsAppParamPrefix`, `AllowedOrigin`.

Limits: `/process` is synchronous with a 29 s cap (API Gateway), so Phase 1 handles
single-page documents. Multi-page PDFs need async Textract plus a `GET /process/{job_id}` polling route (later).
The presigned PUT binds content type (and size if the client declares it); for hard size limits use presigned POST.

## Local usage

```bash
python -m pipeline.cli path/to/prescription.pdf          # runs Textract (needs AWS creds)
python -m pipeline.cli path/to/file.pdf --ocr-json ocr.json   # offline, from saved OCR output
.venv/bin/pytest
```

## Correcting the scan: /suggest and /match

Users can fix what OCR got wrong (edit name/strength/dose, add a missed medicine, remove a wrong one)
and re-run matching without re-uploading the prescription.

`GET /suggest?q=<text>&limit=<n>` (q needs 2+ characters, limit default 8, max 15) returns
`{"suggestions": [{"brand": "Telma 40 Tablet", "family": "telma", "form": "tablet", "composition": "Telmisartan 40 mg"}]}`.
Prefix matches on the brand family come first, then a typo-tolerant fallback; marketed, unflagged
variants rank first. `composition` is omitted for dataset rows flagged as untrustworthy
(truncated / name-composition mismatch). Served from the family-name list held in memory per container.

`POST /match` takes `{"medicines": [ExtractedMedicine, ...], "corrections": [{"ocr_text", "corrected_brand", "action": "edit|add|remove"}]}`
(max 30 medicines, strings up to 200 chars; `corrections` optional) and returns the same JSON as `/process`.
Medicines with `source: "user"` count as patient-confirmed for the extraction-confidence check only.
The composition must still resolve from the dataset (no AI guessing) and every matcher rule still applies:
exact salt + strength + form, ambiguous variants stay blocked ("Telma" without a strength), and a written
strength that conflicts with the brand blocks substitution.

Corrections are logged anonymously to `CorrectionsTable` (`CORRECTIONS_TABLE`, best-effort, no-op if unset) to
improve OCR later: a random id, timestamp, the single medicine line OCR produced (200 chars max), the corrected
brand and the action. No images, names or other prescription text; rows expire after 180 days (DynamoDB TTL).

## WhatsApp (Phase 3, placeholder)

Meta WhatsApp Cloud API webhook at `/webhook`. Store in SSM under `/sasti-dawai/whatsapp/`:
`verify_token`, `access_token`, `app_secret`, `phone_number_id`.
Warning: the temporary access token in the Meta dashboard expires in 24 hours. Create a
System User in Meta Business settings and generate a permanent token for the deployed app.

## Cost notes

- Textract: free tier 1,000 pages/month for the first 3 months, then about $1.50 per 1,000 pages.
- DynamoDB: on-demand (PAY_PER_REQUEST) because bulk-loading ~250k rows costs cents and idle cost is zero; no capacity planning.
- Gemini Flash: free tier is enough for a demo. Bedrock Nova is pay-per-token.
- S3, Lambda, API Gateway: within free tier at hackathon volume.

## Disclaimer

Sasti Dawai is an informational tool, not medical advice. Generic suggestions are
matched by composition and strength and may contain errors. OCR can misread handwriting.
Always confirm every substitution and the dosing schedule with your doctor or pharmacist
before changing any medicine.
