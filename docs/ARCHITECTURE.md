# Architecture

Live: https://sastidawai.abgupta.me (frontend on Amplify Hosting, custom domain with ACM certificate) calling the HTTP API at
`https://okarxuzju9.execute-api.ap-south-1.amazonaws.com/dev`. Everything runs in `ap-south-1` (Mumbai). Fallback frontend
URL: https://main.d2x27wsv936qyj.amplifyapp.com.

## Pipeline (`pipeline/`)

1. **OCR (`ocr.py`)**: Textract `DetectDocumentText`. Synchronous for images and single-page PDFs; asynchronous S3-based job for multi-page PDFs. Lines keep confidence and bounding boxes.
2. **Rule parser (`parser.py`)**: finds medicine lines and Rx shorthand: `1-0-1`, half doses like `½-0-½`, `OD/BD/TDS/QID/HS/SOS/STAT`, `AC/PC`, Hindi phrases ("khane ke baad"), durations. Geometry links dose lines written beside or below a medicine to it.
3. **LLM transcription (`extract.py`, `vision.py`, `llm.py`)**: Gemini (`gemini-flash-lite-latest`) used only when needed: (a) text fallback for lines the parser cannot read, (b) vision fallback for handwritten prescriptions when Textract confidence is low. Transcribe-only prompts; results capped at medium confidence; vision names not found in Textract text become low confidence and are never substituted. Bedrock (Nova) is available through `LLM_PROVIDER=bedrock` but inactive.
4. **Composition (`composition.py`)**: brand to exact salt composition using the brand dataset, variant-aware, with a confidence ladder (high / medium / low). Ambiguous or flagged variants are low.
5. **Match (`matcher.py`, `normalise.py`)**: `composition_signature` (every salt, strength, dosage form including release type) is looked up in the generics table; match only on identical signature.
6. **Timing and schedule (`timing.py`)**: deterministic normaliser groups doses by time of day.
7. **Savings (`core.py`)**: monthly and yearly, tablets/capsules only, excluding courses under 30 days and unknown prices.
8. **Edit flow**: `suggest.py` (autocomplete from an in-memory sorted family list; prefix first, typo fallback), `match_request.py` (`/match`), `corrections.py` (anonymous log).

## Deployment (`template.yaml`, AWS SAM)

- **S3** uploads bucket: private, SSE, lifecycle expiry 1 day.
- **DynamoDB** (on-demand): Brands, Generics (pk `signature`, sk `drug_code`), Corrections (TTL `expires_at`), WhatsApp message dedupe (TTL).
- **Lambda** (Python 3.12, arm64): Upload (10 s), Process (29 s, 1024 MB), Suggest (10 s), Match (29 s), Webhook and Worker (WhatsApp stubs; worker 120 s).
- **API Gateway HTTP API** with CORS limited to `AllowedOrigin`; integration limit about 30 s, hence the 29 s timeout and a time budget inside `/process`.
- **SSM Parameter Store** SecureString for the Gemini key; per-function IAM roles.
- **Amplify Hosting**: manual zip deploy of the Vite build; custom domain with ACM certificate.
- Data stores are loaded with `scripts/load_*.py` (see DATA.md).

## Result JSON

`/process` and `/match` return the same shape: extracted medicines with confidence, matched Jan Aushadhi product (or none and a reason), schedule by time of day, savings (monthly, yearly), warnings and the disclaimer.

## Frontend (`frontend/`)

React + Vite + Tailwind: Landing, Progress, Result, MedEditor (edit/add/remove with autocomplete) and Counter ("show at pharmacy counter", large font). Atkinson Hyperlegible for readability. `npm run dev:mock` runs against bundled sample data.
