# PaperScout

For ML researchers: an agent that decides which new arXiv papers fit their research topic,
learns from their corrections, and sends them a weekly digest.

My own topic is brain tumor detection and segmentation in MRI. In one month (2 October to
1 November 2026) arXiv's cs.CV and eess.IV had 3,997 new papers. 495 of them mention
"segmentation", and only 14 say "brain tumor". Keyword search fails both ways, so
PaperScout judges each paper by its meaning and gives a reason for every verdict.

Phase 3 project for the Arbisoft internship (web track). The proposal was approved on
18 November 2026.

## Status

| Week | What | State |
| --- | --- | --- |
| 1 | Scaffold, model interface (Groq and Ollama), paste a link and get a verdict | In progress: scaffold done |
| 2 | Memory, corrections, the unclear path, retry and fallback, trace view | Not started |
| 3 | Supervisor, digest, MCP server, eval on both models, deployment | Not started |
| Final | Code freeze, README, presentation, demo video | Not started |

## Architecture

```
React (Vite) --> Django + DRF API --> SQLite (papers, verdicts, corrections)
                        |
                        v
          Supervisor (free-text requests)
             +--> Judge worker  --> fetch_arxiv, search_library, get_topic,
             |                      find_similar_corrections, compare_with_saved, save_paper
             +--> Digest worker --> kept papers --> ranked summary
                        |
                        v
          Model interface --> Groq (hosted) | Ollama (local)

Hooks: guard and log every tool call --> trace log (JSONL)
ChromaDB: abstracts and corrections
MCP server: library resource + search tool
```

Only the first line exists so far: the React page calls the Django API's health check.

### Decisions from the proposal review

- **The digest is on demand.** It runs from a button, or from the request "What was new for
  me this week?", over papers saved in the last 7 days. A scheduled weekly digest is the
  stretch goal.
- **The "unclear" path.** A paper is unclear when its first-pass score is from 0.40 up to
  (not including) 0.70, or when the verdict is still invalid after one retry. Unclear papers
  check past corrections and compare with saved papers before the final verdict. The path
  tests use a mocked model that returns fixed scores, so they are not flaky.
- **Eval balance.** 20 of the 50 hand-labelled papers are relevant: 8 of the 20 in the
  correction set and 12 of the 30 in the held-out set, so both sets are 40% relevant.
- **The MCP server moves to Week 3**, because Week 2 is the heaviest week.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and Node.js 20 or newer.

Backend (http://127.0.0.1:8020). It uses port 8020, not Django's default 8000, so it can
run next to RunBoard's backend:

```bash
cd backend
cp .env.example .env
uv sync
uv run python manage.py migrate
uv run python manage.py runserver 8020
```

Frontend (http://localhost:5173), in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

The header says "API connected" when the frontend can reach the backend.

## Tests

```bash
cd backend
uv run python manage.py test
uv run ruff check .
```

```bash
cd frontend
npm test
npm run lint
```

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/api/v1/health/` | `{"status": "ok", "database": "ok"}`, or 503 when the database cannot be reached |

## Repository layout

```
backend/    Django project (config/) and the papers app
frontend/   React + Vite + Tailwind
prompts.md  Significant prompts, what came back, and what I changed
```
