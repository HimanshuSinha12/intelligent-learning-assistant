# Evaluation plan

Run with `python -m evaluation.run_evaluation`. The results are written to `evaluation/results/report.md` and `results.json`.

* **Dataset** (`evaluation/test_dataset/dataset.json`):
  - The 4 original sample sources.
  - 17 retrieval queries, each with a phrase marking the relevant passage.
  - Expected key concepts per source.
  - 14 student answers graded by hand (0, 0.25, 0.5 or 1).
  - 2 topics that are absent from the material.
* **Metrics** (`evaluation/metrics.py`):
  - Recall@k and MRR.
  - Concept coverage of the notes.
  - Groundedness: share of statements whose content words appear in the source.
  - Quiz schema validity and the share of questions with a citation.
  - Grading MAE and band agreement against the human grades.
  - Refusal rate on the absent topics.
  - Cache hit rate, agent success rate, median latency, tokens and estimated cost.
* **Configurations compared**:
  - Chunking of 800/120 with k=5, 400/60 with k=3, and 150/30 with k=3, all offline.
  - OpenAI generation and embeddings, which run only when `OPENAI_API_KEY` is set.
* **Honesty rules**:
  - Every number is produced by the script.
  - A configuration that did not run is reported as not run.
  - The dataset is small and was written by the author, which the report states.
