# Evaluation results (generated)

| Metric | Result (mean of repeats) | Why it matters |
|---|---|---|
| Scenario pass rate | 8.0 / 8 | End-to-end: every use case reaches its success condition |
| Slot accuracy - OS | 16.0 / 16 | Extraction validated against labelled utterances |
| Slot accuracy - issue category | 16.0 / 16 |  |
| Slot accuracy - tried fixes (exact set) | 16.0 / 16 | Includes negated/question/symptom look-alikes |
| Fix-repeat violations | 0 | Target 0: a tried fix is never suggested again |
| Confirmation-gate violations | 0 | Target 0: tickets only written after an explicit yes |
| Invented ticket IDs in replies | 0 | Target 0: every ID shown exists in the store |

## Reproducibility

- Command: `python scripts/run_evaluation.py --repeats 3`
- Extractor: offline rule-based extractor (deterministic, no model)
- Repeats: 3 (wall time 0.0s) · scenarios: 8 · labelled utterances: 16
- Python 3.14.2 on Darwin 24.5.0; streamlit 1.68.0, pytest 9.2.0
- Batch size: n/a (one message per turn). Quantisation: n/a offline; for Ollama it is whatever the pulled tag ships (record `ollama show <model>` output in the report).
