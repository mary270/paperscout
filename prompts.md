# Prompts log

Significant prompts to Claude Code, what came back, and what I changed. Newest last.

## Week 1, step 1: scaffold (18 November 2026)

**Prompt:** "Start Week 1, step 1: the repo, the Django and React scaffold, and the README
with the architecture diagram." The plan was reviewed before any code was written.

**What came back:** a Django 6.1 + DRF backend with a health endpoint at
`/api/v1/health/`, a React + Vite + Tailwind frontend that shows whether the API is
reachable, a README with the architecture and the decisions from the proposal review, and
tests on both sides.

**What I changed or checked:**

- `uv` picked Python 3.14 by default. It was pinned to 3.12, because ChromaDB (Week 2) may
  not have wheels for 3.14 yet, and Django 6.1 needs 3.12 or newer.
- The first settings test reloaded `config.settings` inside the test process, which could
  leave broken settings behind for later tests. It now loads the settings in a separate
  Python process.
- In the first browser check the header said "Cannot reach the API" even though the
  PaperScout backend was running: RunBoard's backend was also on port 8000 and answered
  with a 404. PaperScout now uses port 8020, and the frontend treats any answer that is
  not PaperScout's health reply as "not running", with a test for the 404 case.
- **Visual style.** Prompt: "copy the UI style from this website" (an academic-writing
  blog). Claude read the page's computed styles and copied the look only, not the logo or
  name: Epilogue headings (weight 500, slightly tight letter spacing), Pontano Sans body
  text, charcoal `#2F2E30` on white, a purple accent `#7237EB`, pill-shaped badges and a
  large centred heading. The tokens are in `frontend/src/index.css`. The reference site has
  no dark mode, so the dark styles from the first version were removed.
- `npm audit` reports 6 high-severity issues, all from one ReDoS advisory in `picomatch`
  (GHSA-fc5q-39xc-vjpf), which Vite and Vitest use. The advisory covers every version, so
  there is no fix to install yet. It affects the dev tools only, not the built page.

## Week 1, step 2: model interface (18 November 2026)

**Prompt:** "Start step 2": one model interface with two providers, Groq and Ollama, each
able to stand in for the other.

**What came back:** `backend/llm/`, a small package that does not import Django:

- `ChatProvider`: one class for both providers, because both speak OpenAI's
  chat-completions format. Every failure becomes a `ModelError` with a kind (`auth`,
  `rate_limit`, `unavailable`, `timeout`, `model_missing`, `bad_request`, `bad_response`)
  and a message that says what to do, for example "Run: ollama pull qwen2.5:3b".
- `ModelClient`: tries the providers in order. It fails over only for problems another
  provider can fix, and records which providers it skipped so a trace can show it later.
- `python manage.py check_models --failover`: a live check of each provider.
- 34 new tests, all against `httpx.MockTransport`, so they run offline.

**What I changed or checked:**

- Kept agent-lab's rate-limit handling (wait as told, at most 30 s, 3 retries), because
  the Groq free tier hit it in week 4.
- A wrong key or a refused request does **not** fail over. Sending the same bad request to
  the second provider would hide a bug in our code behind a slower answer.
- Tool arguments are accepted both as a JSON string (OpenAI's format) and as an object
  (Ollama's own API uses objects). Checked live on 19 November: Ollama's OpenAI endpoint
  sends a JSON string, like Groq, so the object case is only a safety net.
- Arguments that are not valid JSON are kept as raw text, so the judge in step 4 can show
  the model its mistake and retry.
- Not every model obeys a forced tool choice, so the docstring says the caller must still
  check which tool was called.
- **Live check (19 November):** `check_models --failover` reported 2 of 2 providers
  working, and the failover request was answered by Groq (first choice) in 0.9 s.
- **One live tool call to Ollama (`qwen2.5:3b`), on a CPU-only laptop:**
  - With the tool forced, it called `give_verdict` with valid arguments in about 10 s
    (173 input + 78 output tokens).
  - Without forcing, it answered in plain text and called no tool. So the judge in step 4
    must always force the verdict tool, and still check that it was called.
  - It said **skip** for "U-Net for glioma segmentation on BraTS" against the topic "brain
    tumor segmentation", which is a clear keep. One example proves nothing, but it is an
    early sign that the 3b model may be much weaker than Groq's 120b model. The Week 3
    side-by-side eval will measure it.

## Week 1, step 3: fetch_arxiv (19 November 2026)

**Prompt:** "Start step 3": the `fetch_arxiv` tool, with caching and a pause between
requests, tested against a mocked arXiv response.

**What came back:** `backend/agent/` (Django-free, like `llm/`):

- `arxiv_ids.py`: turns a pasted id or link into an arXiv id, including old-style ids,
  versions and `/abs/`, `/pdf/` and `/html/` links. Anything else is refused with a
  message saying what to paste.
- `arxiv.py`: the client, a process-wide 3-second throttle, a JSON file cache, the tool
  definition the judge will see, and `run_tool`, which returns errors as data.
- `python manage.py fetch_paper <id or link>`: a live check.
- 36 new tests (75 backend tests in total).

**What I changed or checked:**

- Before writing the parser, I called the real API three times to see the actual shapes: a
  real paper, an id that does not exist (an empty feed with 0 results), and a malformed id
  (an entry titled "Error" whose id contains `/api/errors`). The test replies copy those
  shapes, with a made-up paper.
- The first draft of the test file had a syntax error and a confusing test for a missing
  title. Both were rewritten before running.
- A paper that is not found is not cached, so a paper posted later can still be fetched.
- Live check: U-Net (1505.04597) came from arXiv in 1.1 s, then from the cache in 0.0 s.
  2401.99999 gave "arXiv has no paper with id 2401.99999", and "glioma segmentation" was
  refused before any request.
- The "…" at the end of a cut-off abstract showed as `�` in the Windows console, so the
  command prints "..." instead.
