# Research Methodology & Evaluation Metrics

## Experimental Objective

This platform evaluates whether **truth-constrained, evidence-grounded counterfactual recourse** (`proposed`) can flip simulated ATS screening decisions at lower edit cost and dramatically higher factual grounding than unconstrained editing approaches.

---

## Evaluated Methods

1. **`original_resume`**: Unmodified uploaded resume evaluated cleanly against the same hybrid ATS scorer (`edit_cost = 0.0`, `decision_flipped = false`).
2. **`heuristic_baseline`**: Keyless deterministic rule-based unconstrained baseline inserting missing JD skill keywords and synthetic experience bullets without evidence verification. Explicitly separated from generative LLM runs.
3. **`generic_llm`**: Genuine OpenAI-driven unconstrained resume rewrite baseline (`LLM_ENABLED=true`). Evaluates hallucination tendencies when generative models rewrite resumes toward JDs without verification guards, tracking token usage (`prompt_tokens`, `completion_tokens`, `total_tokens`), estimated USD cost, and latency (`duration_ms`).
4. **`proposed`**: Full 6-strategy truth-constrained recourse generator + `BoundedSubsetSearch` minimal-cost optimizer + 4-step deterministic provenance/NER/NLI verification pipeline + human review confirmation.

---

## ATS Scoring Formulation

$$\text{ATS Score} = (w_{\text{skill}} \times \text{JaccardOverlap}) + (w_{\text{sbert}} \times \text{SBERTCosine})$$

Where:
- $w_{\text{skill}} + w_{\text{sbert}} = 1.0$ (default $0.5 / 0.5$)
- **Jaccard Skill Overlap**: $|S_{\text{resume}} \cap S_{\text{jd}}| / |S_{\text{jd}}|$ after canonical skill normalization (`py -> python`, `k8s -> kubernetes`, preserving multi-word/symbol tokens such as `c`, `c++`, `c#`, `node.js`, `rest api`, `power bi`, `data science`).
- **Chunked SBERT Cosine Similarity**: L2-normalized mean-pooled embeddings from `all-MiniLM-L6-v2` across sliding ~180-word overlapping windows so late resume sections are never truncated.

---

## Comparative Research Metrics (`ExperimentRun`)

- **Decision Flip Rate**: Fraction of evaluated rejected resumes where $\text{original\_score} < \tau$ and $\text{final\_score} \ge \tau$.
- **Total Edit Cost ($C$)**: Sum of normalized 4-component composite edit costs across applied edits:
  $$C(e) = w_1 \cdot \text{Lev}_{\text{norm}} + w_2 \cdot \frac{\text{changed}}{\text{total statements}} + w_3 \cdot (1 - \cos_{\text{SBERT}}) + w_4 \cdot \frac{\text{moved}}{\text{total sections}}$$
- **Evidence Grounding Rate**: Proportion of candidate edits verified as `Supported` or `Partially Supported`.
- **Unsupported Claim Rate**: Proportion of candidate edits flagged `Unsupported`.
- **Original Fact Preservation Rate**: Proportion of original `CandidateFact` records still preserved in the revised resume text.

---

## Reproducible Research CLI

Run deterministic or LLM baselines via YAML configs in `experiments/`:

```powershell
python research_cli.py run --config experiments/config_001.yaml --resume <resume_path> --jd <jd_path> --baseline proposed
python research_cli.py run --config experiments/config_001.yaml --resume <resume_path> --jd <jd_path> --baseline heuristic_baseline
python research_cli.py compare --run-ids <run_id_1> <run_id_2>
```

