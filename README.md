# PaperScout

For ML researchers: an agent that decides which new arXiv papers fit their research topic,
learns from their corrections, and sends them a weekly digest.

My own topic is brain tumor detection and segmentation in MRI. In one month (2 October to
1 November 2026) arXiv's cs.CV and eess.IV had 3,997 new papers. 495 of them mention
"segmentation", and only 14 say "brain tumor". Keyword search fails both ways, so
PaperScout judges each paper by its meaning and gives a reason for every verdict.

Phase 3 project for the Arbisoft internship (web track). The proposal was approved on
18 November 2026.

**Read-only demo:** https://paperscout-demo.netlify.app shows my saved papers, verdicts,
traces and paper-at-a-glance from a snapshot (`frontend/public/demo`). Judging new papers
needs the agent and a Groq key, so it runs locally (see below). The demo is the React page
built with `VITE_DEMO=true` (`netlify.toml`, `frontend/src/demo.js`).

## Status

| Week | What | State |
| --- | --- | --- |
| 1 | Scaffold, model interface (Groq and Ollama), paste a link and get a verdict | Done: paste to verdict end to end, with a Playwright test. Eval candidates collected and labelled |
| 2 | Memory, corrections, the unclear path, retry and fallback, trace view | Done: memory, library, corrections, the agent loop, fallback, trace view, paper at a glance; 95% test coverage at the time |
| 3 | Supervisor, digest, MCP server, eval on both models, deployment | Supervisor, digest, Ask box, labelling page, the eval (two pilots, the full eval on 49 papers, a second model on the pilot), and the MCP server done. Deployment: a public link from my laptop (Cloudflare tunnel) and a Dockerfile for a host. Not done: the full eval on the second model |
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

Built so far: the first line works end to end. The page sends a pasted link to the API,
the judge fetches the paper from arXiv and asks the model, and the paper and its verdict
are saved in SQLite and shown in the reading list. The supervisor, the digest worker,
ChromaDB, hooks and the MCP server come in Weeks 2 and 3.

### The model interface

`backend/llm/` is one interface with two providers. Groq and Ollama both speak OpenAI's
chat-completions format, so one class (`ChatProvider`) serves both; only the address, key
and model differ. `ModelClient` tries the providers in `LLM_PROVIDERS` order.

| Provider | Model | Why |
| --- | --- | --- |
| Groq (hosted, free tier) | `openai/gpt-oss-120b` | Used in the week 4 and 5 work, where it followed tool-call instructions well. The 20b model looped on multi-step questions. Fast, but the free tier has per-minute and daily limits. |
| Ollama (local) | `qwen2.5:3b` | Runs on a laptop without a GPU, needs no key and has no rate limit, and is trained for tool calls. Slower and weaker than the 120b model, which the side-by-side eval in Week 3 will measure. |

How failures are handled:

| What happened | What PaperScout does |
| --- | --- |
| Rate limited (429) | Waits as long as the provider asks (up to 30 s, 3 times), then lets the next provider answer |
| Provider down, timed out, or the model is not pulled | The next provider answers, and the result records the failover |
| Wrong key, or the request was refused (400) | Stops with the provider's message; another provider would not fix it |
| Groq has no key set | Groq is left out of the order |

Check both providers with real requests (uses a few Groq tokens):

```bash
cd backend
uv run python manage.py check_models --failover
```

### The fetch_arxiv tool

`backend/agent/arxiv.py` gets one paper's title, authors, categories and abstract from the
public arXiv API. It needs no key.

- **Input:** whatever the user pastes: `2401.12345`, `2401.12345v2`, `arXiv:2401.12345`,
  old ids such as `hep-th/9901001`, or an arxiv.org `/abs/`, `/pdf/` or `/html/` link.
  Anything else is refused before arXiv is called.
- **Polite to arXiv:** at most one request every 3 seconds across the whole process, as
  arXiv's API terms ask. A busy reply (429 or 5xx) is retried twice.
- **Cache:** one JSON file per paper in `backend/.cache/arxiv/` (not committed). A specific
  version is cached for good; "the latest version" is refreshed after a week. A paper
  that was not found is not cached.
- **For the agent:** `TOOL` is the definition the judge will see, and `run_tool` never
  raises: errors go back to the model as `{"ok": false, "kind": ..., "error": ...}`.

Try it on a real paper:

```bash
cd backend
uv run python manage.py fetch_paper https://arxiv.org/abs/1505.04597
```

### The judge

`backend/agent/judge.py` decides keep or skip for one paper against the research topic.

### The research topic (memory)

The topic is stored in the database (`papers.models.Topic`) and shown above the paste box,
where it can be edited. Each edit adds a row, so the history is kept, and every verdict
records the topic it was judged against: changing the topic does not change verdicts
already given. Until the first edit, the starting topic from `RESEARCH_TOPIC` is used.
The `get_topic` tool (`backend/agent/topic.py`) reads it for the agent loop in W2-5.

### The library (ChromaDB) and duplicates

Every judged paper's title and abstract is added to a ChromaDB collection
(`backend/agent/library.py`), embedded with ChromaDB's default model (all-MiniLM-L6-v2,
run on the CPU, downloaded once, about 80 MB). Before a pasted paper is judged, the library
is searched: the same arXiv id, or a paper with similarity **0.92 or more**, counts as a
near-copy. A near-copy is not judged again; the page says which saved paper it copies and
how similar it is.

The threshold was checked with the real model on the 137 eval candidates:

| | Similarity |
| --- | --- |
| The two most similar **different** papers | 0.824 |
| Median nearest different paper | 0.661 |
| **Near-copies** (sentence dropped or reworded, title case changed) | 0.989 to 1.000 |

The library is a helper, not the record: if it cannot be searched, the paper is judged as
usual and the problem is logged. ChromaDB's anonymous telemetry is turned off. Tests and
the Playwright run use an in-memory library with a hashed bag-of-words embedding, so they
never open the real library or download the model.

```bash
cd backend
uv run python manage.py library sync                  # add every saved paper
uv run python manage.py library search "glioma MRI"   # most similar saved papers
uv run python manage.py library check 2611.24440      # would this paper be a duplicate?
```

`search_library` is the tool the agent loop (W2-5) will call.

### Corrections

Each card has **Wrong? Mark as keep / skip**, with an optional note saying why. A
correction is saved as a new verdict from the user, so the reading list and its filters
show the corrected decision, and the card shows what the model said. The model's verdict
is kept, and correcting back adds another correction.

Every correction also goes into a second ChromaDB collection, embedded from the paper's
title and abstract, with what the model said, what the user said and the note. The
`find_similar_corrections` tool (`backend/agent/corrections.py`) finds the corrections on
the papers most similar to a new one. The model is never retrained: similar corrections
are shown to it as examples.

Each result has a similarity and a `likely_applies` hint (0.6 or more). It is only a hint.
With the real model on the 137 eval candidates, papers in unrelated fields stayed below
about 0.56, but medical-imaging papers of different kinds reached 0.6 to 0.7 with each
other. So the tool tells the model to read each correction's title and note rather than
trust the number. The Week 3 eval measures whether corrections help.

```bash
cd backend
uv run python manage.py library corrections "stroke lesion segmentation"
```

### The agent loop

`backend/agent/loop.py` turns the judge into an agent: the model chooses its tools, and
**hooks** (`backend/agent/hooks.py`) check every call before it runs and after. The rules
are in code, so the paths are reliable and testable:

1. **No verdict before `fetch_arxiv`.** An early `give_verdict` is blocked and the model is
   told why.
2. **A duplicate stops the run.** If `search_library` reports one, no verdict is given.
3. **The unclear rule.** A verdict scored from 0.40 up to 0.70 is blocked until both
   `find_similar_corrections` and `compare_with_saved` have run.
4. **A budget of 8 tool calls.** After that, only `give_verdict` is allowed, and it is
   forced.

1. (continued) "Read" means `fetch_arxiv` and `get_topic` succeeded and `search_library`
   was tried. The search may fail without blocking the verdict: the library is a helper.

A paper arXiv does not have stops the run at once. Groq's `tool_use_failed` (a required
tool call the model did not make) gets one reminder, like a text answer. An invalid verdict
goes back to the model once; after a second, the **fallback model** (`qwen/qwen3.8-27b` on
Groq, `LLM_FALLBACK_MODEL`) continues the same conversation, and two invalid verdicts from
it end the run.

**Keeping it cheap.** Every model call resends the whole conversation, so:

- `search_library`, `find_similar_corrections` and `compare_with_saved` take no arguments.
  The loop passes them the fetched paper, so the abstract is not repeated in every call,
  and a duplicate check always uses the full text.
- The model gets short tool results (top 3 matches, titles and reasons cut); each step
  keeps the full result for the trace.

**The page uses the agent.** Each verdict records its path (clear or unclear), whether the
fallback was used, and a `run_id`. Every step is written to `backend/logs/agent.jsonl`
(not committed), with each model call's time and how much of it was spent waiting for
the provider's rate limit.

| Path (same papers) | W2-5a | W2-5b |
| --- | --- | --- |
| Unclear ("Answer or Defer?") | 16,881 to 19,669 tokens, 37 to 149 s | 10,195 tokens, 11 s |
| Clear (IDH paper) | 11,425 tokens | 5,680 tokens, 5.6 s |
| Duplicate | 4,982 tokens | 3,640 to 3,719 tokens |

The rate limit is the slow part: in one duplicate run, 9.0 of 12.8 s were spent waiting for
Groq's per-minute token limit.

First live run on Groq (`judge_paper`, 23 November 2026):

| Paper | Path | Steps | Tokens |
| --- | --- | --- | --- |
| Cityscapes (already saved) | duplicate | fetch, topic, search (1.000), stop | 5,187 |
| IDH mutation in gliomas | unclear | fetch (timed out, fetched again), topic, search, verdict 0.62 **blocked**, corrections, compare, keep 0.78 | 19,669 |
| VLM confidence on brain MRI | clear | fetch, topic, search, corrections, skip 0.34 | 11,425 |

The rules worked, but the agent uses 5 to 20 times the tokens of the Week 1 judge, and the
runs took 67 to 149 seconds. Shorter tool results come in W2-5b.

### The supervisor and the digest

`POST /api/v1/ask/` takes a request in plain words (`backend/agent/supervisor.py`):

| Request | Plan | Workers |
| --- | --- | --- |
| one bare link | judge (decided by code, no model call) | judge |
| "Which 3 of these should I read first? <links>" | rank | judge each, then digest |
| "What was new for me this week?" | digest | digest (kept papers of the last 7 days) |
| anything else | unsupported | none |

The links are found by code, never by the model, so none can be dropped or invented. The
model decides only the intent, and code checks it against the request (for example "rank"
with one link becomes "judge"). How many to mark "read first" is also read by code ("top 3",
"which 2", default 5), and a paper judged skip is never marked read first. The digest worker
(`backend/agent/digest.py`) must list every paper exactly once; otherwise it is asked once
more, and then the papers are ordered by verdict and score, and the result says so.

```bash
cd backend
uv run python manage.py ask "Which 3 of these should I read first? 2611.13912 2611.24440 2611.17712"
uv run python manage.py ask "What was new for me this week?"
```

**On the page** there is one box. A single arXiv link is judged directly, as before.
Several links, or words ("Which 3 of these should I read first? ...", "What was new for me
this week?"), go to the supervisor, and the answer appears above the reading list: the
reading order with the papers to read first marked, each with why, and any paper that could
not be judged. Enter sends; Shift+Enter adds a line.

Speed: papers already in the reading list are instant. A new paper takes the full agent run
and its summary; on Groq's free tier this was 8 to 88 seconds per paper, mostly waiting for
the per-minute token limit (69 s of waiting in one request with two new papers).

### The trace view

Every agent run is saved with all its steps (`AgentRun`, `AgentStep`): a verdict, a
duplicate, or a failure, which keeps the steps it made before failing. **Show trace** on a
card lists them in plain words, with the path, the model and tool calls, the tokens, the
time and how much of it was spent waiting for the rate limit. Blocked steps (the rules at
work) are marked, so the trace shows why an unclear paper took the longer path.

```
clear | 5 model calls, 5 tool calls, 7,737 tokens, 6.8 s
  ✓ Read the paper: A Tumour-Aware Multimodal Framework for Explainable Prediction ...
  ✓ Read your research topic.
  ✓ Checked your library: not a duplicate. Closest saved paper 0.69: "Explainable and ..."
  ✓ Looked for your corrections on similar papers: none yet.
  ★ Verdict: keep 0.78
```

`GET /api/v1/papers/<id>/trace/` serves it. A corrected paper still shows the model's run.

### The paper at a glance

After the verdict, each paper gets a short summary on its card: **research problem,
research gap, what it does, results, limitations and future work**, each with the part of
the paper it came from (abstract, introduction, conclusion, ...). This helps when I have
collected 10 to 15 papers for a problem and need to decide which to read in full.

- The introduction, conclusion, limitations and future work are not in the abstract, so
  they are read from **arXiv's HTML version** of the paper (`arxiv.org/html/<id>`,
  `backend/agent/fulltext.py`), with the same 3-second throttle and a cache. Only those
  sections are sent to the model, each cut to a length.
- When a paper has no HTML version, the summary uses the abstract, and the card says so.
- Every point names its source, or says **"Not stated in the paper"**. The model is told
  never to fill a point by guessing, and a point without a source is refused.
- It does not change the verdict, which is still judged on the abstract (as the eval
  measures). If the summary fails, the verdict is kept and the card offers to try again.

```bash
cd backend
uv run python manage.py crux 2611.17712     # print it for any paper
uv run python manage.py crux --missing      # make it for saved papers without one
```

This changes one limit from the proposal ("abstracts only"): the paper is still arXiv
only, but the summary reads the introduction and conclusion from arXiv's HTML.

### Comparing with saved papers

`compare_with_saved` (`backend/agent/compare.py`) is for unclear papers. It returns the 3
kept papers and the 2 skipped papers most similar to the new one, each with its similarity
and **the reason for its verdict** (the model's reason, or the user's note when they
corrected it). The library stores each paper's latest decision and reason, so corrections
count. Concrete examples of what the user kept are a better guide than the topic text
alone.

```bash
cd backend
uv run python manage.py library compare 2611.11793
```

- **The verdict** (`agent/verdict.py`) is a Pydantic model: `decision` (keep or skip),
  `score` (0 to 1) and `reason` (20 to 600 characters). The decision must agree with the
  score: keep means a score of 0.5 or more. The `give_verdict` tool schema is generated
  from the model, so the two cannot drift apart.
- **The model must call `give_verdict`.** The tool is forced, because `qwen2.5:3b` answers
  in plain text otherwise. A missing call, invalid JSON or a verdict that fails the check
  goes back to the model with what to fix, once. A second failure stops with a clear
  error; in Week 2 it goes to the fallback model instead.
- **The paper is data, not instructions:** the abstract is wrapped in `<paper>` tags, and
  the prompt tells the model to ignore instructions inside it.
- **Week 1 is a fixed path:** fetch, then judge. In Week 2 it becomes a loop where the
  model chooses its own tools (library search, past corrections, saved papers).

Judge papers from the command line (uses about 1,000 Groq tokens per paper):

```bash
cd backend
uv run python manage.py judge_paper 1505.03540 1604.01685
uv run python manage.py judge_paper 1505.03540 --provider ollama
```

First live run, 19 November 2026, on five papers with known answers:

| Paper | Groq `gpt-oss-120b` | Ollama `qwen2.5:3b` |
| --- | --- | --- |
| 1505.03540 Brain tumor segmentation with deep networks | keep 0.92 | invalid verdict twice |
| 1809.10486 nnU-Net (reports a brain tumour task) | keep 0.80, then 0.73 | skip 0.00 |
| 1610.02391 Grad-CAM (named in the topic) | keep 0.85 | skip 0.00 |
| 1505.04597 U-Net (cells, not brain) | keep 0.70 | invalid verdict twice |
| 1604.01685 Cityscapes (street scenes) | skip 0.05 | skip 0.00 |

Groq was right on all five, in about 2 seconds each. The 3b model gave two invalid
verdicts (it filled the verdict tool with the paper's own fields) and skipped two papers
the topic clearly covers, at about 15 to 18 seconds each. Five papers prove nothing on
their own; the Week 3 eval on 50 labelled papers will measure it properly.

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
npm run test:e2e
```

**Coverage** (the proposal asks for 70% on core logic):

```bash
cd backend
uv run coverage run manage.py test
uv run coverage report
```

92% of `agent`, `llm`, `evals` and `papers` (tests and migrations not counted; 404 backend
tests); 99% of the agent. The least covered are the parts that only run live: the
`run_eval` command (it needs Groq; the eval logic it calls, `evals/runner.py`, is
tested), the `mcp_server` command (its test starts it as a subprocess, which coverage does
not see), the real ChromaDB setup (tests use an in-memory library, so the embedding model
is never downloaded) and the printing in the `crux` and `eval_candidates` commands. It
was 95% before the eval and MCP commands were added.

`npm run test:e2e` is the Playwright test: a real browser pastes links on the page and
checks the verdicts, the "already in your reading list" message, the errors, the filters
and a reload. Playwright starts its own backend (port 8021, a fresh SQLite file in the
temp folder) and frontend (port 5177), so it never touches the dev servers or
`db.sqlite3`. The backend runs with `PAPERSCOUT_E2E=true`, which judges with the fixed
stand-ins in `backend/papers/e2e.py` instead of arXiv and Groq: the same answer every
time, no tokens. Settings refuse that flag unless `DJANGO_DEBUG=true`.

## Eval

`eval/` holds the hand-labelled eval: 137 candidate papers from arXiv (September to
November 2026); I labelled 49 of them by hand. `manage.py run_eval` judges a correction
set (recording a correction wherever the agent disagrees with my label), then a held-out
set with an empty memory and again with those corrections.

I first ran a 20-paper **pilot** twice (10 correction papers, 10 held-out papers), then
the **full eval** on all 49 papers, all on `openai/gpt-oss-120b`, and the pilot again on a
second model, `qwen/qwen3.8-27b`.

**Full eval, all 29 held-out papers (5 relevant), strict labels:**

| Held-out set (29) | Precision | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- |
| Before corrections | 0.38 | 1.00 | 0.56 | 21 of 29 |
| After corrections | 0.71 | 1.00 | 0.83 | 27 of 29 |

It never missed a relevant paper. Before, it kept 8 papers close to my topic (brain MRI
without tumours, general medical-imaging tools); after the correction phase (20 papers
saved with my labels, 2 corrections), 6 of those 8 became right skips and no decision
changed the other way. One run per paper, so the size of the effect needs repeated runs.

**The pilots:**

| Held-out pilot (10) | Precision | Recall | F1 | Accuracy |
| --- | --- | --- | --- | --- |
| Run 1 (broad labels), before | 0.67 | 0.50 | 0.57 | 6 of 9 (1 run failed) |
| Run 1 (broad labels), after | 0.33 | 0.20 | 0.25 | 4 of 10 |
| Run 2 (strict labels), before | 0.71 | 1.00 | 0.83 | 8 of 10 |
| Run 2 (strict labels), after | 0.83 | 1.00 | 0.91 | 9 of 10 |
| Qwen (strict labels), before | 1.00 | 0.80 | 0.89 | 9 of 10 |
| Qwen (strict labels), after | 1.00 | 0.80 | 0.89 | 9 of 10 |

- **Run 1:** the corrections did not help. The agent's reasons showed why: my labels were
  broader than my topic text (I had said yes to prostate MRI and chest X-ray Grad-CAM
  papers).
- **Run 2:** I made the labels strict (yes only for brain tumour detection or
  segmentation in MRI), changed 13 labels with a note on each, and ran it again.
- **Qwen** makes the opposite mistake to gpt-oss-120b: no wrong keeps, but it missed one
  relevant paper.

Details, and how to run it: [eval/README.md](eval/README.md).

## MCP server

PaperScout is also an MCP server, so any MCP client (Claude Desktop, Claude Code, the MCP
Inspector) can use my library and the agent. It uses the same database, ChromaDB library
and agent as the app: a paper judged through MCP appears on the page, and the other way
round. Code: `backend/papers/mcp_server.py`, built with the official `mcp` Python SDK (v2).

| Kind | Name | What it gives |
| --- | --- | --- |
| Resource | `paperscout://topic` | My research topic, the text every paper is judged on |
| Resource | `paperscout://library` | My reading list: the kept papers, newest first (at most 50), with verdict, score, reason and whether I corrected it; skipped papers are only counted |
| Tool | `search_library(query, limit, decision)` | My saved papers by meaning, most similar first. `decision` is `keep` (default), `skip` or `any` |
| Tool | `get_paper(arxiv_id)` | One saved paper: abstract, latest verdict, the verdict history (my corrections included) and the paper at a glance |
| Tool | `judge_paper(arxiv_id)` | Runs the PaperScout agent on a new arXiv paper and saves it, as if pasted on the page. A saved paper or a near-copy comes back as it is |

The two read tools are marked read-only. `judge_paper` is marked as writing and as
reaching outside (arXiv and the model), so a client can ask before calling it. Errors the
model can act on (not an arXiv id, a paper not saved, the model failing) come back as tool
errors with a plain message.

Start it over stdio (a client normally starts it itself):

```bash
cd backend
uv run python manage.py mcp_server
```

**Claude Desktop:** Settings → Developer → Edit Config opens `claude_desktop_config.json`.
Add the server, with the path to your `backend` folder, then restart Claude Desktop:

```json
{
  "mcpServers": {
    "paperscout": {
      "command": "uv",
      "args": [
        "run", "--directory", "C:\\path\\to\\paperscout\\backend",
        "python", "manage.py", "mcp_server"
      ]
    }
  }
}
```

If Claude Desktop cannot find `uv`, give its full path as `command` (on Windows usually
`C:\\Users\\<you>\\.local\\bin\\uv.exe`). The server reads `backend/.env` like the app, so
`judge_paper` needs the Groq key there.

Try it with "Which of my saved papers use Grad-CAM?" (search_library), "Tell me about
2611.17712" (get_paper), or "Judge https://arxiv.org/abs/2611.13912 for me" (judge_paper).

**Inspector:** `npx @modelcontextprotocol/inspector uv run python manage.py mcp_server`
from `backend/` opens a page to call each tool by hand.

MCP clients start the server with only a few of your environment variables, not everything
set in your shell. To point the server at a database or library somewhere else, give the
variables to the client: in the Claude Desktop config under `"env"`, or with
`-e DJANGO_DB_PATH=... -e LIBRARY_DIR=...` before `uv` in the Inspector command. If the
server ends up on an empty database, every resource and tool says so and how to fix it.

## Deployment

Two ways, both running the app in production mode (`DJANGO_DEBUG=false`), with the built
React page and the Django API on one port, like Vite's proxy in development.

### A public link from my laptop (what I use)

```powershell
winget install --id Cloudflare.cloudflared    # once
powershell -ExecutionPolicy Bypass -File deploy\public_link.ps1
```

`deploy/public_link.ps1` builds the React page, prepares a separate database and library in
`backend/.cache/public` (from `deploy/seed.json` the first time), starts the app with
waitress on port 7860, and opens a Cloudflare quick tunnel to it. cloudflared prints the
public address, `https://<random words>.trycloudflare.com`. Free, with no account and no
card. It works only while the window is open and the laptop is awake, and the address
changes each time. Ctrl+C stops both.

Papers judged through the link stay in `backend/.cache/public` between runs and never
touch my own `db.sqlite3`. The Groq key comes from `backend/.env`; Ollama is not used.
There is no login, so anyone with the address can judge papers with my Groq key (free tier,
so it costs nothing, but they use up my daily tokens) and change the topic there.

### A hosted service (Docker)

The `Dockerfile` runs the same app on a host that builds Docker images. I set it up for
Render's free web service, but Render asks for a payment card even for the free plan (as do
Hugging Face's Docker Spaces), so I use the public link above instead.

What the `Dockerfile` does:

1. Builds the React page (`npm run build`).
2. Installs the backend with uv, from `uv.lock`.
3. While building: creates the database, loads my saved papers from `deploy/seed.json`,
   collects Django's static files and builds the ChromaDB library. This also downloads the
   embedding model into the image, so the app starts ready.
4. Runs gunicorn on Render's port (`$PORT`) with one process (one writer for SQLite and
   ChromaDB) and 4 threads. The timeout is 5 minutes, because judging waits when Groq asks
   it to.

Django serves the page with WhiteNoise when `frontend/dist` exists. Only Groq is used (no
Ollama on Render). The labelling page, the MCP server and the eval stay local. With the
library and embedding model loaded the app uses about 140 MB of memory; the free instance
has 512 MB.

**Deploy it on Render:**

1. Sign up at https://render.com with GitHub, then **New → Web Service** and pick this
   repository.
2. **Language:** Docker. **Branch:** the one to deploy. **Instance type:** Free (Render
   still asks for a card). Render finds the `Dockerfile` at the top of the repository.
3. Under **Environment Variables**, add:

   | Name | Value |
   | --- | --- |
   | `GROQ_API_KEY` | my Groq key |
   | `DJANGO_SECRET_KEY` | a new random key: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |

4. **Deploy web service.** The first build takes a few minutes; the **Logs** tab shows it.
   The address is on the service's page, for example `https://paperscout.onrender.com`.

Render deploys again by itself after every push to that branch.

**Limits of Render's free instance:**

- It sleeps after 15 minutes without visitors; the next visit takes about a minute to wake
  it.
- Its disk is not kept: after a sleep, restart or new deploy it starts again from
  `deploy/seed.json`. Papers judged online are lost then.
- It has no login, so anyone with the address can judge papers with my Groq key (free tier,
  so it costs nothing, but they use up my daily tokens) and change the topic.

To refresh the saved papers in the image, export them from my local database and push again:

```bash
cd backend
PYTHONUTF8=1 uv run python manage.py dumpdata papers --indent 1 -o ../deploy/seed.json
```

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/api/v1/topic/` | The current topic: `{"text", "updated_at", "is_default"}` |
| GET | `/api/v1/papers/<id>/trace/` | Every step of the agent run behind the paper's verdict |
| POST | `/api/v1/papers/<id>/crux/` | Make (or remake) the paper at a glance |
| POST | `/api/v1/papers/<id>/correct/` | `{"decision": "keep" or "skip", "note": "..."}`: correct the verdict (201 with the paper, its new verdict and the model's) |
| PUT | `/api/v1/topic/` | `{"text": "..."}` (20 to 1000 characters): replace the topic |
| GET | `/api/v1/health/` | `{"status": "ok", "database": "ok"}`, or 503 when the database cannot be reached |
| POST | `/api/v1/papers/` | Body `{"paper": "<arXiv id or link>"}`. Judges the paper and saves it: 201 with the paper and its verdict. A paper already saved comes back as it is (200, `"already_saved": true`) with no model call. |
| GET | `/api/v1/papers/` | Saved papers, newest first, 20 per page, each with its latest verdict. `?decision=keep` or `?decision=skip` filters. |
| GET | `/api/v1/papers/<id>/` | One saved paper with its latest verdict. |

Errors come back as `{"error": "...", "kind": "..."}`:

| Status | kind | When |
| --- | --- | --- |
| 400 | `invalid_id` | The text is not an arXiv id or link (arXiv is not called) |
| 400 | `fetch_failed` | arXiv has no such paper, or could not be reached |
| 503 | `model_unavailable` | No model provider answered |
| 502 | `invalid_verdict` | The model gave no valid verdict in 2 tries |

Nothing is saved when judging fails. The request waits for the judge, which takes about
2 to 4 seconds on Groq and much longer on a local model; a background job is not needed
for one user.

## Repository layout

```
backend/    Django project (config/), the papers app, llm/ (the model interface)
            and agent/ (fetch_arxiv, the verdict and the judge)
frontend/   React + Vite + Tailwind; e2e/ holds the Playwright test
eval/       Eval candidates, labels and the split
deploy/     seed.json (my saved papers for the deployed app) and public_link.ps1
Dockerfile  The deployed app: React page and Django API in one container
prompts.md  Significant prompts, what came back, and what I changed
```
