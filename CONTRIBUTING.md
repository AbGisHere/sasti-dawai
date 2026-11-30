# Contributing

Thanks for your interest in Sasti Dawai.

1. Fork and clone, then `python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`.
2. Run `.venv/bin/pytest` before and after your change (all tests must pass).
3. Keep the safety rules intact (see [docs/SAFETY.md](docs/SAFETY.md)). Any change to matching, normalisation or
   composition logic needs a test. A missed match is acceptable; a false "same medicine" is not.
4. Never commit datasets, secrets, real prescriptions or anything containing patient data. Use synthetic fixtures only.
5. Open a pull request with a short description of what changed and why.

By contributing you agree your work is released under the MIT License.
