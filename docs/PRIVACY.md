# Privacy

Prescriptions are sensitive. The design goal is to hold as little as possible, for as short a time as possible.

## What is stored

- **Uploaded file:** private S3 bucket, server-side encryption, **deleted automatically after 1 day** by a lifecycle rule. Uploads use short-lived presigned URLs.
- **Result:** not stored. It is returned to your browser and not written to a database.
- **Corrections (optional, best-effort):** if you edit, add or remove a medicine, we log one anonymous row to DynamoDB: a random id, timestamp, the single medicine line text OCR produced (max 200 characters), the corrected brand, and the action. No images, no names, no other prescription text. Rows expire after **180 days** (DynamoDB TTL). Purpose: build an OCR-misread alias table.
- **Logs:** CloudWatch logs contain counts and step names only, never prescription content.

## Third parties

- Amazon Textract (AWS) processes the uploaded file for OCR.
- Google Gemini receives either individual text lines the parser could not read, or, for handwritten prescriptions with low OCR confidence, the prescription image, solely to transcribe it. Review Google's terms before using with real patient data. An all-AWS alternative (Amazon Bedrock) is implemented but inactive.

## Secrets

The Gemini key is stored in AWS Systems Manager Parameter Store as a KMS-encrypted SecureString, never in the repository.

## Repository

No real prescriptions or datasets are committed. Fixtures are synthetic.
