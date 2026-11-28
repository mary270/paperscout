# The PaperScout eval

The eval measures whether PaperScout keeps the right papers, on papers it has never seen,
before and after my corrections. The proposal, with Laraib's review:

- 50 arXiv papers labelled by hand, about 20 of them relevant.
- **Correction set:** 20 papers (8 relevant). I correct the agent's wrong verdicts on these.
- **Held-out set:** 30 papers (12 relevant). Never corrected; accuracy is measured here.
- Both sets are 40% relevant, so they are comparable.
- Precision (how many kept papers were really relevant) and recall (how many relevant
  papers were kept), before and after corrections, for both models (Week 3).

## Files

| File | What it is |
| --- | --- |
| `candidates.csv` | 137 papers from arXiv, 2 Sept to 19 Nov 2026, collected on 20 Nov. **I label these.** |
| `eval_set.csv` | The 50 chosen papers and their set. Made from the labels by `eval_split`. |

## Step 1: label the candidates

**The quick way: the labelling page.** With the backend running
(`uv run python manage.py runserver 8020`), open **http://127.0.0.1:8020/label/**. It
shows one paper at a time (title, abstract, the search that found it) with **Yes / No /
Skip** (keys Y, N, S), an optional note and Undo. Each answer is written straight into
`candidates.csv`. Papers come from the group with the fewest labels so far, so a short
session gives a mix. The page only runs with `DJANGO_DEBUG=true`.

**Or by hand:**

Open `candidates.csv` in Excel or Google Sheets. For each paper, read the title and
abstract (or open `url`) and fill in **`label`**:

- **`yes`**: I would want to read this for my research (brain tumor detection or
  segmentation in MRI, with deep learning, including explainability such as Grad-CAM
  used to help label brain tumor data).
- **`no`**: I would not.
- **Empty**: not sure, or not labelled yet. These papers are left out of the eval.

Write a short `note` when the decision was hard, for example "brain MRI but stroke, not
tumours". The notes help explain the eval results later.

How to decide:

- Label what I would **want to read**, not what shares a keyword. A glioma paper that
  never says "brain tumor" is still a yes. A segmentation paper about roads is a no.
- The `group` column only says which search found the paper. It is not a label: a paper
  in `brain_mri` can be a yes, and a paper in `tumour` can be a no (for example a
  clinical statistics paper with no imaging).
- Label at least **24 yes and 36 no**, so `eval_split` has some choice in each group.
  The 60 `tumour` papers will give most of the yes labels; the other groups give most of
  the no labels.
- Decide each paper on its own, before running PaperScout on it, so the agent's answer
  cannot influence the label.

Save the file as CSV (UTF-8), with the same name.

## Step 2: make the split

```bash
cd backend
uv run python manage.py eval_split
```

It reads the labels, picks 20 relevant and 30 other papers (spread across the groups), and
writes `eval_set.csv`. The choice is seeded, so the same labels always give the same
split. If there are too few labels it says how many more are needed.

I labelled 49 papers, fewer than the 60 the default split needs, so I used
`eval_split --all`: every labelled paper, 40% to the correction set. With my first
(broad) labels, 22 yes and 27 no, that gave a correction set of 20 (9 yes) and a held-out
set of 29 (13 yes). With the strict labels (run 2 below), 9 yes and 40 no, it gives 20
(4 yes) and 29 (5 yes).

## Step 3: run the eval

```bash
cd backend
uv run python manage.py run_eval --pilot     # the 20-paper pilot (what I ran)
uv run python manage.py run_eval             # all 49 papers
uv run python manage.py run_eval --report    # only print the results table
```

Three phases, in order:

1. **correction:** the agent judges the correction-set papers one by one. Each paper is
   then saved to a temporary library with my label, and where the agent disagreed, a
   correction with my note is recorded, as if I had corrected it on the page.
2. **before:** the held-out papers, with an empty memory.
3. **after:** the same held-out papers, with the memory from step 1.

Held-out papers are never added to the memory. It runs on Groq `openai/gpt-oss-120b`
only, with no Ollama failover, so a rate limit cannot quietly swap in the small model.
Results are written to `results/groq.jsonl` after every paper; if the run stops (Groq's
daily limit, no internet), running the same command again resumes where it stopped.

## Results: two pilots (25 November 2026)

Groq's free tier allows 8,000 tokens a minute and has a daily limit, and one paper costs
about 7,000 to 11,000 tokens, so I started with pilots. `--pilot` runs 10
correction papers (up to half of them relevant, so the agent can be corrected both ways)
and 10 held-out papers (5 yes, 5 no) before and after, chosen by the file's order, never
by results.

I ran it twice. Run 1 used my first labels. What it showed (below) made me make the
labels strict, and run 2 used those. The results of run 1 are kept in
`results/*-broad-labels.*`; run 2 is in `results/groq.jsonl` and `results/summary.json`.

| Held-out set | Precision | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- |
| Run 1 (broad labels), before | 0.67 | 0.50 | 0.57 | 6 of 9 (1 failed) |
| Run 1 (broad labels), after | 0.33 | 0.20 | 0.25 | 4 of 10 |
| **Run 2 (strict labels), before** | 0.71 | 1.00 | 0.83 | 8 of 10 |
| **Run 2 (strict labels), after** | 0.83 | 1.00 | 0.91 | 9 of 10 |

### Run 1: broad labels

| Phase | Papers | Precision | Recall | F1 | Accuracy | Tokens |
| --- | --- | --- | --- | --- | --- | --- |
| correction | 10 | 0.50 | 0.75 | 0.60 | 0.60 | 97,649 |
| held-out, before | 10 (1 failed) | 0.67 | 0.50 | 0.57 | 6 of 9 | 71,360 |
| held-out, after | 10 | 0.33 | 0.20 | 0.25 | 4 of 10 | 79,092 |

"Keep" is the positive answer. The correction phase recorded 4 corrections: 3 papers the
agent kept and I labelled no, 1 it skipped and I labelled yes. One "before" run failed with
a Groq tool-call error (`tool_use_failed`) and counts as neither right nor wrong.

**What it shows:** the corrections did not help in this pilot. Only two decisions changed
between before and after, and both became wrong:

- DART (2611.08271, label yes): keep 0.55 before, skip 0.42 after.
- Lung tumour segmentation with CBAM ENet (2610.33479, label no): skip 0.30 before,
  keep 0.73 after.

**Why I do not read more into it:**

- Two flips in ten papers is within the model's run-to-run noise: I had already seen one
  borderline paper go from skip 0.34 to keep 0.60 between two runs with nothing changed.
- The agent judges against my topic text ("brain tumor detection and segmentation in
  MRI ... Grad-CAM"), but my labels were broader: I said yes to prostate MRI segmentation
  and to Grad-CAM on chest X-rays. The agent's reasons say exactly this ("does not address
  brain tumor ..."). Corrections cannot fix a topic text that disagrees with the labels.

### Run 2: strict labels

The labels and the topic had to agree before anything could be measured. I chose to make
the labels strict rather than widen the topic: **yes only for brain tumour detection or
segmentation in MRI**. I applied that rule to all 49 papers before running anything
again. 13 papers changed from yes to no, each with a note saying why: brain MRI without
tumours (5), other organs or general tools (7), and DART, which uses BraTS only as one
benchmark for general anomaly detection. No "no" changed. That left 9 yes and 40 no.

| Phase | Papers | Precision | Recall | F1 | Accuracy | Tokens |
| --- | --- | --- | --- | --- | --- | --- |
| correction | 10 (4 yes) | 0.67 | 1.00 | 0.80 | 0.80 | 101,199 |
| held-out, before | 10 (5 yes) | 0.71 | 1.00 | 0.83 | 8 of 10 | 59,394 |
| held-out, after | 10 (5 yes) | 0.83 | 1.00 | 0.91 | 9 of 10 | 70,059 |

The correction phase recorded 2 corrections, both papers the agent kept and I labelled no
("Bridging Human and Model Attention: Explainability Analysis of CNN, Mamba, and ViT
Architectures with Gaze-Based Validation", 2610.12703, and "Learning from the Right
Regions: Class-Conditioned Explanation Guidance for Medical Imaging", 2610.24381).

**What it shows:** the result moved the right way. Exactly one held-out decision changed:
the breast MRI faithfulness paper (2609.25978, label no) went from keep 0.73 (wrong) to
skip 0.35 (right). Recall stayed 1.00: no relevant paper was missed, before or after.
PhaseAT (2610.01807, label no) stayed a wrong keep in both.

**Why I claim only that much:**

- One paper is the whole difference. With ten papers and one run each, that is not
  enough to separate an effect from the model's run-to-run noise.
- The changed paper took the clear path, where the rules do not require the corrections
  tool. The saved correction-set papers it saw through `search_library` may have helped,
  or it may be noise.

The full eval and a second model came next (below).

## Results: the full eval (27 and 28 November 2026)

All 78 runs with the strict labels on `openai/gpt-oss-120b`: the 20 correction papers,
then the 29 held-out papers (5 relevant, 24 not) before and after. Groq's daily limit
stopped it after the first two "after" papers, so the rest ran the next day; the command
resumed by itself. 571,300 tokens in all; no failed runs and no fallback model. Results:
`results/full/` (`groq.jsonl`, `summary.json`, `run.log`).

| Held-out set (29) | Precision | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- |
| Before corrections | 0.38 | 1.00 | 0.56 | 21 of 29 |
| **After corrections** | **0.71** | **1.00** | **0.83** | **27 of 29** |

The correction phase judged 20 papers and recorded 2 corrections, both papers the agent
kept and I labelled no: 2610.12703 (attention explainability with gaze, not tumours) and
2611.10070 (frequency-consistent synthesis for medical images, a general tool).

**Before**, the agent never missed a relevant paper but kept 8 that are close to my topic:
brain MRI without tumours (super-resolution, image generation), general medical-imaging
tools (an annotation tool, generalist segmentation, a 3D foundation model) and
explainability on other organs, mostly scored 0.55 to 0.75.

**After**, 6 of those 8 changed from a wrong keep to a right skip, and no decision changed
the other way:

| Paper | Before | After |
| --- | --- | --- |
| 2609.25978 Faithfulness evaluations, a breast MRI case study | keep 0.65 | skip 0.42 |
| 2610.01807 PhaseAT, domain generalization | keep 0.65 | skip 0.38 |
| 2611.10960 Anatomy-activated mixture of experts, 3D pre-training | keep 0.55 | skip 0.38 |
| 2611.17919 Vessel2Brain, 3D brain image generation | keep 0.60 | skip 0.34 |
| 2611.21412 Super-resolution of clinical brain MRI | keep 0.72 | skip 0.45 |
| 2611.23189 Retrieval-augmented generalist segmentation | keep 0.55 | skip 0.38 |

Still wrong after: MedImgAnnotator (2611.22450, keep 0.62 both times) and VoxForge
(2611.25309, keep 0.75 then 0.73). Recall stayed 1.00.

**What I claim, and what I do not:**

- On these 29 unseen papers, with the memory from the correction phase, PaperScout kept
  every relevant paper and dropped 6 of its 8 near-topic keeps. All 6 changes went the
  right way; if decisions flipped at random, 6 of 6 in one direction would happen about
  3% of the time.
- What helped is the whole memory from the correction phase, not only the two corrections:
  the 20 correction-set papers are saved with my labels, and `search_library` shows the
  closest of them on every path. Four of the six changes took the clear path, where the
  corrections tool is not required.
- One run per paper, and the "before" and "after" runs were on different days. I have seen
  one borderline paper move from skip 0.34 to keep 0.60 with nothing changed, so the size
  of the effect needs repeated runs.

## A second model (`qwen/qwen3.8-27b`, the pilot)

The same 20-paper pilot as run 2 (strict labels) on a second model. Groq counts its limits
per model, so it ran while `gpt-oss-120b` waited. Results: `results/qwen/`.

| Held-out pilot (10, 5 relevant) | Precision | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- |
| gpt-oss-120b, before | 0.71 | 1.00 | 0.83 | 8 of 10 |
| gpt-oss-120b, after | 0.83 | 1.00 | 0.91 | 9 of 10 |
| qwen3.8-27b, before | 1.00 | 0.80 | 0.89 | 9 of 10 |
| qwen3.8-27b, after | 1.00 | 0.80 | 0.89 | 9 of 10 |

The two models make opposite mistakes: gpt-oss-120b keeps every relevant paper and some
near-topic ones; Qwen keeps nothing wrong but missed one relevant paper (2611.11833 before
corrections, 2611.11071 after). Qwen's correction phase recorded 1 correction, and two
borderline held-out decisions changed, one to right and one to wrong, so its accuracy
stayed 9 of 10. About 7,400 tokens a paper for both. gpt-oss-120b stays the main model:
for finding papers, a missed relevant paper costs more than an extra abstract to read.

**Next:** run each held-out paper three times on both models, to measure the spread.

## Getting new candidates

```bash
cd backend
uv run python manage.py eval_candidates --force
```

This replaces `candidates.csv`, **including any labels in it**, so it refuses to run
without `--force` when the file exists. The searches and their groups are in
`backend/evals/candidates.py`.
