# Idea Brief: Sasti Dawai

**Live:** https://sastidawai.abgupta.me · **Code:** https://github.com/AbGisHere/sasti-dawai

> **In one line:** photograph your prescription and get the *exact* Jan Aushadhi generic for every medicine, plus a plain-language schedule of when to take what, and how much you save.

## At a glance for judges

| Criterion (weight) | Where Sasti Dawai delivers |
|---|---|
| **Bharat Impact (30%)** | Built for India's chronic patients and their caregivers: handwritten Indian Rx shorthand (`1-0-1`, BD, HS, "khane ke baad"), 245,366 Indian brand variants, the official PMBJP list of 1,815 generics. Example: Telma 40 at ₹245/30 vs Jan Aushadhi Telmisartan 40 mg at ₹12.38/10. One sample BP + diabetes + cholesterol prescription saves **₹458/month (~₹5,500/year)**. Mobile-first, low-vision font, "show at pharmacy counter" view. |
| **Working AWS Build (25%)** | Live in ap-south-1 (Mumbai): Amplify Hosting → API Gateway → Lambda (Python 3.12, arm64) → Amazon Textract + DynamoDB + S3 (1-day auto-delete) + SSM Parameter Store, all defined in AWS SAM, least-privilege IAM per function, 351 automated tests. See [BUILD_SUMMARY.md](https://github.com/AbGisHere/sasti-dawai/blob/main/BUILD_SUMMARY.md). |
| **Innovation (25%)** | Exact *composition-signature* matching (every salt + strength + dosage form, including SR/DR release type), so it never guesses. "AI reads, verified data decides, the patient confirms": AI only transcribes handwriting, and the patient can fix any name with autocomplete from 245k brands, then recheck. Anonymous corrections become an OCR-misread dictionary. |
| **Demo & Storytelling (20%)** | A 3-minute demo video of the real live app: printed and handwritten prescriptions, an honest "continue as prescribed" when there's no exact match, edit and recheck, and the pharmacy counter view. |

## The problem

A person with blood pressure, diabetes or cholesterol buys the same few medicines every month, often for life. Most
buy branded versions. The government's Jan Aushadhi scheme (PMBJP) sells the same salts as generics, typically 50
to 90 percent cheaper, and out-of-pocket medicine spending is a large share of what Indian households pay for
health. So why do people not switch?

- **They cannot tell what is "the same".** A brand name hides the salt, and Telma, Telma-H and Telma-AM are different medicines. A wrong guess is a safety risk, so careful people stick with the brand the chemist hands over.
- **Prescriptions are hard to read.** Handwriting plus shorthand (`1-0-1`, `BD`, `AC`, "khane ke baad") is opaque to patients and caregivers.
- **The incentive is misaligned.** Branded sales are what many counters push, and nobody is paid to point to the cheaper exact equivalent.

## Who it is for

- **Elderly chronic-care patients and their caregivers**, often a son or daughter managing parents' medicines from another city.
- **Low-income and middle-income families**, especially in Tier 2 and Tier 3 towns, where every rupee of monthly medicine cost matters and a Jan Aushadhi Kendra may be nearby.
- **Doctors and pharmacists**, who get a fast, checkable comparison they can confirm in seconds.

## How it works

1. **Upload** a photo or PDF of the prescription (mobile-first, direct to S3 through a presigned URL).
2. **Read**: Amazon Textract extracts the text and layout; a deterministic parser understands Rx shorthand, Hindi phrases, durations and dose lines written beside or below a medicine. An LLM is used only to transcribe lines the parser cannot read, never to decide anything.
3. **Identify**: each brand is looked up among 245,366 brand variants in DynamoDB to get its exact salt composition, variant-aware.
4. **Match**: the composition is turned into a signature (every salt, every strength, dosage form and release type) and looked up among 1,815 official Jan Aushadhi products. Match only if identical, otherwise "continue as prescribed".
5. **Confirm**: the user sees a schedule grouped by time of day, monthly and yearly savings and warnings, can edit, add or remove any medicine, and can show a large-font view at the pharmacy counter.

## What makes it different

- **Exact composition-signature matching**, not fuzzy "similar medicine" search. No 40 mg as 2 x 20 mg, no crossing salts, strengths or SR/ER/DR release types.
- **AI reads, verified data decides, human confirms.** Research (RxScribe Bench, arXiv 2609.13280) finds the best vision-language models get only about 47 to 58 percent of medicine fields right on Indian prescriptions and hallucinate 9 to 16 percent. So the model is confined to transcription, its output is capped at medium confidence, and substitution decisions come only from verified datasets. We tested AI composition guessing; Gemini invented a composition for a made-up brand, so we turned it off.
- **Built for real Indian prescriptions:** shorthand, Hindi phrases, handwriting fallback, low-vision-friendly font, pharmacy-counter view.
- **Honest by design.** When there is no exact generic, it says so. Flagged dataset rows (about 26k truncated and 8k mismatched) are never substituted.
- **Private by default.** Uploads auto-delete after one day; no patient data stored; logs never contain prescription content.

## Impact

- **Money:** Telma 40 (Rs 245 for 30 tablets) maps to Jan Aushadhi Telmisartan 40 mg (Rs 12.38 for 10 tablets). A sample prescription covering BP, diabetes and cholesterol saves about **Rs 458 per month, roughly Rs 5,500 per year** (synthetic example; real savings depend on the prescription).
- **Adherence and understanding:** a plain schedule by time of day replaces cryptic shorthand, helping patients and caregivers take the right dose at the right time.
- **Trust:** strict safety rules and visible "continue as prescribed" outcomes mean users see the tool is cautious, not salesy.

## Measuring impact

- Rupees saved per prescription and per user per month (already computed per result).
- Percentage of medicines with an exact Jan Aushadhi match.
- Percentage of medicines users correct after scanning, tracked through the anonymous corrections table, as a direct accuracy signal and a source for an OCR-misread alias table.

## Built on AWS

S3, Lambda, API Gateway, Textract, DynamoDB, SSM Parameter Store, Amplify Hosting, CloudWatch, IAM and SAM, all in Mumbai (ap-south-1), within Free Tier and credits. See [BUILD_SUMMARY.md](https://github.com/AbGisHere/sasti-dawai/blob/main/BUILD_SUMMARY.md).

## Roadmap

WhatsApp bot (the channel Indian families already use), Hindi and regional replies via Amazon Translate, nearest Jan Aushadhi Kendra via Amazon Location Service, and a pharmacist mode.

*Same medicine, different brand. Confirm with your doctor or pharmacist before switching. This is not medical advice.*
