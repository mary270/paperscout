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

## Getting new candidates

```bash
cd backend
uv run python manage.py eval_candidates --force
```

This replaces `candidates.csv`, **including any labels in it**, so it refuses to run
without `--force` when the file exists. The searches and their groups are in
`backend/evals/candidates.py`.
