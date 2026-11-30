# Safety guardrails

Principle: **AI reads, verified data decides, a human confirms.** A missed match only costs some money; a false
"same medicine" can hurt a patient. Every rule below fails closed and is enforced in code, not in a prompt. Rules
live mainly in `pipeline/normalise.py`, `pipeline/composition.py` and `pipeline/matcher.py`, with tests in
`tests/test_matcher.py`, `tests/test_composition.py`, `tests/test_normalise.py`, `tests/test_vision.py`,
`tests/test_llm.py`, `tests/test_match.py` and `tests/test_core.py` (351 tests overall; run `pytest`).

| Guardrail | Why | Where |
|---|---|---|
| Exact match only: every salt, every strength, dosage form and release type (SR/ER/DR) identical via composition signature | Equivalence must be provable, not "similar" | `matcher.py`, `normalise.py`; `test_matcher.py`, `test_normalise.py` |
| No 40 mg to 2 x 20 mg (never combine or split doses) | Changes dosing; prescriber's decision | `matcher.py`; `test_matcher.py` |
| Never cross salts, strengths or forms (IR != SR, succinate != tartrate) | Different pharmacology and dosing | `normalise.py`, `matcher.py` |
| Variant-aware brands: Telma, Telma-H, Telma-AM are distinct; fuzzy matching never absorbs suffixes; ambiguous variants stay blocked | Combination variants contain extra drugs | `composition.py`; `test_composition.py` |
| No substitution when extraction or composition confidence is low | Do not act on uncertain reads | `matcher.py`, `composition.py`; `test_matcher.py`, `test_composition.py` |
| Flagged dataset rows never substituted: about 26k truncated combination rows, about 8k name/composition mismatches | The source data is imperfect | `scripts/load_brands.py`; `test_composition.py` |
| AI never decides composition | We tested it: Gemini invented a composition for a made-up brand ("Zyntrol"); that path was turned off | `composition.py`, `llm.py`; `test_llm.py` |
| LLM is transcribe-only; output capped at medium confidence; vision names not present in Textract text are low and never substituted | Models hallucinate; ground against OCR | `vision.py`, `extract.py`; `test_vision.py` |
| No exact match gives "continue as prescribed" | Honest outcome beats a risky guess | `matcher.py`; `test_matcher.py` |
| Dose, timing and duration are never changed | Prescriber's decision | `timing.py`, `core.py`; `test_timing.py` |
| Savings exclude short courses (under 30 days) and unknown prices, and cover tablets/capsules only | Avoid inflated numbers | `core.py`; `test_core.py` |
| User edits keep the guardrails: `/match` re-resolves composition from the dataset; a conflicting written strength blocks substitution | Human input does not bypass rules | `match_request.py`; `test_match.py` |
| Disclaimer always shown | Not medical advice | `formatters.py`, frontend |

## Evidence

RxScribe Bench (arXiv 2609.13280) reports that the best vision-language models get only about 47 to 58 percent of
medicine fields right on Indian prescriptions and hallucinate 9 to 16 percent. That is why models are limited to
transcription and why substitution relies on verified data and user confirmation.

## Known limits

- Handwriting: Textract and the vision fallback can misread it. Low-confidence reads are never substituted, and the user can correct them, but a wrong read that looks confident is possible. Always check the result against the paper prescription.
- Coverage: only products in the loaded datasets can match; brands not in the dataset get "continue as prescribed".
- Dataset errors: the source datasets may be out of date or wrong; Jan Aushadhi availability and prices vary.
- Savings are estimates from dataset prices.
- This is an informational tool. Confirm with your doctor or pharmacist before switching.
