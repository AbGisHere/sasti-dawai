# Security Policy

Sasti Dawai handles images of prescriptions, so privacy and safety bugs matter.

## Reporting a vulnerability

Please use GitHub's **private vulnerability reporting** on this repository (Security tab, "Report a vulnerability").
If that is unavailable, open an issue that says only that you have a security concern, without exploit details,
and a maintainer will arrange a private channel.

Please do not post prescription data, credentials or exploit details in public issues.

## Scope

- Anything that could expose uploaded prescriptions or leak prescription content into logs.
- Anything that could make the matcher suggest a non-identical substitute (a safety bug; see docs/SAFETY.md).
- Misconfigured IAM, CORS or storage in `template.yaml`.

This is a hackathon project maintained on a best-effort basis.
