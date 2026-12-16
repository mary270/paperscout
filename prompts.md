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

## Week 1, step 4: the judge (19 November 2026)

**Prompt:** "Start step 4": the verdict as a Pydantic model (keep or skip, a score and a
reason), the judge, a forced verdict tool, one retry, and tests against a mocked model.

**What came back:**

- `agent/verdict.py`: the `Verdict` model and the `give_verdict` tool, whose schema is
  generated from the model. A keep with a score under 0.5 (or a skip at 0.5 or more) is
  refused as a contradiction and sent back to the model.
- `agent/judge.py`: fetch the paper, then ask for a verdict with `give_verdict` forced.
  A plain-text answer, invalid JSON or a refused verdict goes back to the model once,
  with what to fix. A second failure raises a clear error.
- `python manage.py judge_paper <ids> [--provider groq|ollama]`: a live check.
- `RESEARCH_TOPIC` setting, with my topic as the default.
- 21 new tests with a scripted fake model and fake arXiv (96 backend tests in total).

**What I changed or checked:**

- Week 1 is a fixed path (fetch, then judge), not yet a loop where the model chooses tools.
  The proposal's tool choices (library, corrections, saved papers) need Week 2's memory, so
  the loop comes with them.
- The abstract is wrapped in `<paper>` tags and the prompt says it is data, not
  instructions, so an abstract cannot steer the judge.
- **Crash found live:** Groq wrote a non-breaking hyphen (U+2011) in a reason, and printing
  it crashed the command on the Windows console (cp1252). Both commands now print `?` for
  characters the console cannot show. The verdict itself was fine.
- **Timeout found live:** the first Ollama request timed out at 60 s while the model loaded
  into memory. Each provider now has its own timeout; Ollama's is 180 s
  (`OLLAMA_TIMEOUT`).
- **First live comparison, five papers with known answers** (table in the README): Groq was
  right on all five. `qwen2.5:3b` gave two invalid verdicts (it filled `give_verdict` with
  the paper's title, abstract and categories, twice, even after being told what was
  wrong), skipped Grad-CAM although the topic names it, and gave every paper a score of
  0.00. I did not tune the prompt for the small model; the Week 3 eval will measure it on
  50 papers, and a larger local model (for example `qwen2.5:7b`) is an option there.
- Groq scored nnU-Net 0.80 on one run and 0.73 on the next, at temperature 0. Scores are
  not exactly repeatable, so the eval should not depend on small score differences.

## Week 1, step 5: saving verdicts, the API and the reading list (20 November 2026)

**Prompt:** "Start step 5": save each paper and verdict, an API to paste a link and list
saved papers, and the paste box and reading list on the page.

**What came back:**

- `Paper` and `Verdict` models. A paper can have several verdicts (corrections in Week
  2); the list shows the latest. Each verdict keeps the topic it was judged against and
  its provider, model, attempts, tokens and time, for the eval and cost table later. The
  database refuses a score outside 0 to 1.
- `POST /api/v1/papers/` judges and saves; a paper already saved comes back with no model
  call. `GET /api/v1/papers/` lists newest first, filters by keep or skip, 20 per page.
- The page: a paste box, a reading list with All / Keep / Skip filters, and verdict cards
  (keep or skip, a score bar, title linked to arXiv, authors, reason, and which model
  judged it).
- 17 new backend tests (113 in total) and 10 new frontend tests (14 in total).

**What I changed or checked:**

- `latest_verdict` first ran its own query per paper, which would have made the list one
  query per card. It now picks from the prefetched verdicts; a test pins the list at 3
  queries however many papers there are.
- DRF's session authentication was turned off. The API has no login, and leaving it on
  would apply a CSRF check meant for logged-in sessions.
- Two pastes of the same paper at once: the database's unique id stops a duplicate, and
  the second request returns the saved paper.
- oxlint warned that the list effect set state synchronously. The "loading" state now
  starts in the click handlers, and the effect ignores a reply that arrives after the
  filter changed again.
- Two frontend tests failed once, each taking several minutes; the same 14 tests pass in
  5 seconds on every other run. Only 3.5 GB of 20 GB of memory was free at the time, so
  that run stalled; the tests themselves were fine.
- `npm audit` now reports 0 vulnerabilities. The picomatch advisory noted in step 1 is no
  longer reported, with the same picomatch 4.0.7 installed.
- **Live check through the running API:** MicroBT (2611.13912, micro brain tumor
  segmentation) was judged keep 0.90 in 3.8 s; Cityscapes skip 0.05 in 2.6 s; pasting
  MicroBT again (as `2611.13912v1`) returned the saved verdict in 0.01 s with no model
  call; "glioma segmentation" was refused with 400. The page then listed both papers,
  newest first, with "API connected".

## Week 1, step 6: Playwright test and eval candidates (20 November 2026)

**Prompt:** "Start step 6": a Playwright test from paste to verdict, and the sheet for
labelling the 50 eval papers.

**What came back:**

- **Playwright:** `frontend/e2e/paste-to-verdict.spec.js`. Playwright starts its own
  backend and frontend on separate ports with a fresh database. The backend judges with
  fixed stand-ins (`backend/papers/e2e.py`, on only with `PAPERSCOUT_E2E=true`, which
  settings refuse outside debug mode). One test pastes a relevant and an off-topic paper,
  checks both cards, the "already in your reading list" message, two errors, the filters
  and a reload. It passed on the first run (about 10 to 15 s).
- **arXiv search:** `ArxivClient.search`, sharing the 3-second throttle. The feed parser
  was split so a search and an id lookup read entries the same way.
- **Eval candidates:** `python manage.py eval_candidates` ran 5 searches over
  2 September to 30 November 2026 (cs.CV and eess.IV) and wrote 137 papers to
  `eval/candidates.csv`: 60 brain tumour papers and 77 near and far misses (brain MRI
  without tumours, MRI of other organs, explainability in other medical images, street
  scene segmentation). The near misses are there because a keyword filter gets them
  wrong.
- **Split:** `python manage.py eval_split` picks 20 relevant and 30 other labelled papers,
  spread across the groups, and splits them 8 + 12 relevant into the correction and
  held-out sets, with a fixed seed.
- `eval/README.md`: how to label.
- 24 new backend tests (137 in total).

**What I changed or checked:**

- The window is wider than the proposal's one month (2 October to 1 November), because
  that month had only 14 "brain tumor" papers and Laraib asked for about 20 relevant ones.
- The `group` column is only where a paper came from, not a label. I label every paper
  myself, before PaperScout sees it, so its answers cannot influence the labels.
- `eval_candidates` refuses to overwrite an existing `candidates.csv` without `--force`,
  so labels cannot be lost by running it again.
- The CSV is written with a UTF-8 byte-order mark so Excel shows accents and dashes in
  titles correctly.

## Week 2, W2-1: the topic in memory (21 November 2026)

**Prompt:** "Start W2-1": move the research topic from `.env` into memory, with a
`get_topic` tool and an editable topic on the page.

**What came back:**

- `Topic` model: each edit adds a row, so the history is kept. Until the first edit the
  starting topic from `RESEARCH_TOPIC` is used, and nothing is written to the database.
- `GET /api/v1/topic/` and `PUT /api/v1/topic/` (20 to 1000 characters; saving the same
  text again adds no row).
- The judge, the API and `judge_paper` now read the stored topic. Verdicts already keep
  the topic they were judged against (since step 5), so editing the topic never changes
  an old verdict.
- `agent/topic.py`: the `get_topic` tool for the agent loop (W2-5). Like the other tools,
  it returns errors to the model instead of raising.
- A topic panel above the paste box, with Edit, Save and Cancel, a character count and the
  API's own error messages.
- 14 new backend tests (151 in total), 6 new frontend tests (20 in total) and a second
  Playwright test (edit the topic, reload, still there).

**What I changed or checked:**

- The new Playwright test first failed: "Research topic" matched both the text box and the
  panel, which is labelled "Your research topic". Playwright matches labels by substring,
  unlike Testing Library, so the browser test now asks for the exact label.
- A shell patch put a real line break inside an f-string in `judge_paper.py` (ruff caught
  it as a syntax error). It was fixed with an exact edit.
- The live check only read the topic from the running backend (`is_default: true`), so my
  real topic was not changed by the check.

## Week 2, W2-2: the ChromaDB library and duplicates (21 November 2026)

**Prompt:** "Start W2-2": every saved paper in ChromaDB, a `search_library` tool, and a
near-copy of a saved paper stopping before it is judged.

**What came back:**

- `agent/library.py`: `Library` (add, search by meaning, find_duplicate) over a ChromaDB
  collection with cosine similarity, and the `search_library` tool.
- `papers/library.py`: the app's persistent library with ChromaDB's default embedding
  model, and an in-memory one for tests and Playwright.
- `judge_and_save` now fetches the paper, checks the library, and only then judges. A
  near-copy returns the saved paper with `duplicate` (what was pasted, and how similar).
  New papers are added after they are saved.
- `python manage.py library sync | search | check`.
- The page says "2611.xxxxx looks like a copy of ... (similarity 0.97), so it was not
  judged again".
- 31 new backend tests (182 in total), 1 new frontend test (21), and a near-copy step in
  the Playwright test.

**What I changed or checked:**

- **The threshold was measured, not guessed.** With the real model on the 137 eval
  candidates, the two most similar *different* papers scored 0.824 (two brain tumour
  detection papers) and the median nearest different paper 0.661. Near-copies (last
  sentence dropped, first sentence reworded, title in capitals) scored 0.989 to 1.000. So
  0.92 sits in the gap, with room on both sides.
- **A bug the tests missed:** the command's handler method was named `check`, which
  replaced Django's own `BaseCommand.check()` (system checks), so the real command crashed
  with a TypeError. `call_command` in the tests skips system checks, so they passed. The
  methods are now `run_sync`, `run_search` and `run_check`, and a new test runs the
  command through the real command-line path.
- A test called "arXiv is asked once" first asserted two fetches with no cache, which did
  not prove its name. It now uses a real `FileCache`, as the app does, and asserts one.
- ChromaDB sends anonymous telemetry by default; it is turned off.
- The library never blocks judging: if it fails, the paper is judged and the error is
  logged, and `library sync` rebuilds it from the database.
- ChromaDB's in-memory clients share data within a process, so each test gets its own
  collection (`FreshLibrary`), and tests cannot see each other's papers.
- Live: `library sync` added my 4 saved papers. Searching "glioma segmentation in brain
  MRI" ranked the brain tumour papers first and Cityscapes last (0.048).

## Week 2, W2-3: corrections (21 November 2026)

**Prompt:** "Start W2-3": "Wrong? Mark as keep/skip" with an optional note on each card,
saved and embedded, with the `find_similar_corrections` tool.

**What came back:**

- `Correction` model, and a `source` on `Verdict` (model or user). A correction adds a user
  verdict (score 1.0 for keep, 0.0 for skip, the note as its reason), so the latest
  verdict is always the one that counts and nothing is overwritten.
- `POST /api/v1/papers/<id>/correct/`. It refuses the same decision, an unknown decision, a
  note over 500 characters and a paper without a verdict. The paper's response now
  includes `model_verdict` when the user corrected it.
- `agent/corrections.py`: the corrections memory (a second ChromaDB collection) and the
  `find_similar_corrections` tool. Corrections on the paper being judged are left out.
- The library's stored decision is updated too, so `compare_with_saved` (W2-4) sees the
  corrected decision.
- `library sync` rebuilds the corrections memory; `library corrections "<text>"` searches it.
- The card: a correction button and note, "Corrected by you", and what the model said.
- 27 new backend tests (209 in total), 6 new frontend tests (27 in total), and a
  correction step in the Playwright test.

**What I changed or checked:**

- **The "likely applies" line is a hint, not a rule.** With the real model on the 137
  candidates, the nearest paper in the same group had a median similarity of 0.652, and
  the nearest paper in a different group 0.617: the medical-imaging groups overlap. Only
  unrelated fields separate cleanly (street scenes against tumour papers: at most 0.557).
  Two "brain MRI" papers, one on k-space sampling and one on uncertainty, scored only
  0.372. So no single value means "similar work". The tool keeps 0.6 as a hint and tells
  the model to read each correction's title and note. Whether corrections help is what
  the Week 3 before-and-after eval measures.
- The Playwright check for "Corrected by you" first matched two elements: the badge and
  the end of "...then corrected by you". As with the topic label, Playwright matches text
  by substring, so the check asks for the exact text.
- Shell heredocs mangled the quoting in two patch scripts, so patches are now written to
  files and run from there.

## Week 2, W2-4: compare_with_saved (23 November 2026)

**Prompt:** "Start W2-4": the `compare_with_saved` tool, comparing an unclear paper with the
papers I kept.

**What came back:**

- The library now stores the reason for each paper's latest verdict (the model's reason, or
  my note after a correction), and `search` can keep only kept or only skipped papers.
- `agent/compare.py`: `compare_with_saved` returns the 3 closest kept papers and the 2
  closest skipped ones, with similarity and reason, and how many papers are kept in total.
  It leaves out the paper itself and returns errors as data.
- `python manage.py library compare <id>`.
- 16 new backend tests (225 in total).

**What I changed or checked:**

- Kept and skipped papers are both returned, not only kept ones: "closer to what I
  skipped" is evidence too, and the tool says to read the reasons, not only the numbers.
- One existing test pinned the exact keys of a search result; it was updated for the new
  `reason` key.
- Live, after `library sync`: 2611.11793 (benchmarking explainable brain tumour MRI
  *classification*, judged keep 0.65, an unclear score) was closest to my two kept
  classification papers (0.733 and 0.697, whose reasons mention Grad-CAM and brain MRI),
  further from the kept segmentation paper (0.517) and furthest from Cityscapes (0.384).
- The live database had no corrections yet, so the comparison used the model's reasons
  only.

## Week 2, W2-5a: the agent loop and its rules (23 November 2026)

**Prompt:** "Start W2-5a": the judge becomes an agent loop in which the model chooses its
tools, with hooks enforcing four rules, and path tests against a scripted model.

**What came back:**

- `agent/loop.py`: `run_agent`. The model must call a tool every turn (`tool_choice:
  "required"`), results go back to it, and `give_verdict` ends the run only when it is
  valid and no hook blocks it. Every model call, tool call and block is a `Step`.
- `agent/hooks.py`: fetch before verdict; stop on a duplicate; the unclear rule (0.40 up to
  0.70 needs both evidence tools); a budget of 8 tool calls; and stop at once when arXiv
  has no such paper.
- `llm`: `tool_choice` can now be "required", "auto" or "none" as well as a tool name.
- `judge_paper` runs the loop and prints the path and every step. It saves nothing; the
  page switches to the loop in W2-5b.
- 26 new backend tests (251 in total): the three paths, the rules, the band edges, the
  budget, invalid verdicts, text answers, unknown tools, bad JSON, a model outage and a
  run that never ends.

**What I changed or checked:**

- Two ways a run could get stuck, found by reading the loop before testing it:
  1. A paper that cannot be fetched: the model could never give a verdict, so it would
     loop to the safety limit and report a misleading error. A hook now stops the run with
     arXiv's own message.
  2. The budget used up on an unclear paper: the evidence tools are blocked by the budget,
     but the unclear rule asked for them, so no verdict could pass. After the budget, the
     unclear rule lets the verdict through and the run is still marked unclear.
- One test I wrote first checked nothing (a placeholder body). It now checks that, with the
  rules switched off, the loop's last guard still refuses a verdict on an unread paper.
- **Live on Groq:**
  - **Duplicate:** Cityscapes, already saved, stopped after `search_library` (1.000).
  - **Unclear:** the IDH-mutation paper's first verdict (0.62) was blocked. The agent
    checked corrections (none yet) and compared with my 4 kept papers, then gave keep
    0.78. Its first fetch timed out after 30 s, and it simply fetched again.
  - **Clear:** "Answer or Defer?" got skip 0.34; the agent looked at corrections on its
    own first.
- **Two problems for W2-5b:**
  - 5,187 to 19,669 tokens per paper, against about 1,000 for the Week 1 judge, because
    every call resends the whole conversation, including long tool results.
  - 67 to 149 seconds per paper. The arXiv timeout explains 30 s of it. The rest is
    probably waiting for Groq's per-minute token limit; that is not measured yet.
- **Bug found in my own test run:** `judge_paper 1604.01685` printed "DUPLICATE of
  1604.01685 (similarity 0.761)". The model had searched with a shortened text, so the
  paper's own library entry scored 0.761, and for a same-id match the tool reused that
  score; its result even said `"duplicate": false` inside the duplicate. A same-id match
  now always reports similarity 1.0, and every duplicate says why (`same_arxiv_id` or
  `near_copy`). Three tests pin it, one with that exact short search. The run also shows
  that near-copy detection depends on the model passing the full title and abstract; in
  W2-5b the loop will supply the fetched paper's text itself.

## Week 2, W2-5b: the agent on the page, cheaper, with a fallback (23 November 2026)

**Prompt:** "Start W2-5b": the fallback model after two invalid verdicts, the page switched
to the agent, shorter tool results, the loop passing the paper's text itself, and a JSONL
log with each call's time.

**What came back:**

- **The paper-bound tools take no arguments.** `search_library`,
  `find_similar_corrections` and `compare_with_saved` get the fetched paper from the loop,
  so the abstract is not repeated, and the W2-5a bug (a shortened search text) cannot
  happen.
- **Short results for the model**, full results kept in each step.
- **Read before verdict:** fetch and topic must succeed, and the library search must be
  tried.
- **Fallback:** `qwen/qwen3.8-27b` on Groq continues the same conversation after two
  invalid verdicts.
- **Rate limit:** `ChatResult.rate_limit_wait_ms` records time spent waiting on 429s.
- **Log:** `papers/agent_log.py` writes every step to `backend/logs/agent.jsonl`.
- **Page:** `judge_and_save` runs the agent. Near-copies are now found by the agent's
  `search_library` instead of a code check before it, so the duplicate path shows in the
  trace. A library entry with no database row returns 409 "run library sync".
- `Verdict` records `path`, `run_id` and `fallback_used`; the card says when a paper was
  unclear or the fallback was used.
- The Playwright stand-in model plays the agent's turns.
- 27 new backend tests (278 in total), 1 new frontend test (28); both Playwright tests
  pass.

**What I changed or checked:**

- **A budget bug found by a test:** "budget spent" was only marked when the next tool was
  blocked, so an unclear verdict straight after the last allowed call was sent to fetch
  evidence the budget no longer allowed. It is now marked as soon as the budget is used.
- **A design conflict:** requiring the library search to *succeed* would let a broken
  library block every verdict, breaking the W2-2 promise. It now only has to be tried.
- **Groq's `tool_use_failed`, found live:** Groq refused a whole request (400) when the
  model wrote text instead of the required tool call, and the run failed as if Groq were
  down. It now gets one reminder, like a text answer; a second ends the run as an invalid
  verdict, not an outage.
- **Measured on the same papers:**

  | Path | W2-5a | W2-5b |
  | --- | --- | --- |
  | Unclear | 16,881 to 19,669 tokens, 37 to 149 s | 10,195 tokens, 11 s |
  | Clear | 11,425 tokens | 5,680 tokens, 5.6 s |
  | Duplicate | 4,982 tokens | 3,640 to 3,719 tokens |

- **The slow part is the rate limit, now measured:** in one duplicate run, 9.0 of 12.8 s
  were spent waiting for Groq's per-minute token limit.
- **The model is not consistent on a borderline paper:** "Answer or Defer?" got skip 0.34
  in W2-5a and keep 0.60 now. That is what corrections and the eval are for.
- Seven existing API tests changed because they encoded the one-call judge: token counts
  (4 model calls), the topic now read through `get_topic` rather than the system prompt,
  near-copies found by the agent (3 model calls, no verdict), and one test that deleted a
  paper from the database but not from the library.

## The paper at a glance (23 November 2026)

**Prompt:** when I paste a paper, tell me its research problem, research gap, what it
does, its results and its future work, from the abstract, the introduction and the
conclusion, together with the score. (I decided this myself, as a change to the proposal's
"abstracts only" limit.)

**What came back:**

- `agent/fulltext.py`: reads arXiv's HTML version of a paper and keeps only the
  introduction, a research-gap or contributions subsection, the discussion, the conclusion,
  and limitations or future work, each cut to a length. Throttled and cached; a 404 means
  "no HTML version", and the summary then uses the abstract.
- `agent/crux.py`: one forced `give_crux` call. Each of the six points has a text and a
  source; "not_stated" is required when the text does not say it.
- The summary is made after the verdict and saved on the paper (`crux`, `crux_basis`,
  `crux_error`). A failure never loses the verdict. `POST /api/v1/papers/<id>/crux/` and
  `crux --missing` make it later.
- The card shows "Paper at a glance", open for the paper just judged, with a source tag on
  each point.
- 27 new backend tests (305 in total), 2 new frontend tests (30), and a step in the
  Playwright test.

**What I changed or checked:**

- Before writing the parser I fetched real arXiv HTML pages. A 2026 paper had a "Research
  Gap, Novelty, and Contributions" subsection and a "Limitations and Future Directions"
  subsection inside its discussion, so subsections are searched too. Even a 2015 paper
  (U-Net) had an HTML version. A missing HTML version answers 404.
- One "Limitations and Future Directions" section fills two parts, so it is sent to the
  model once.
- **Live:**
  - The IDH paper's gap came from its research-gap subsection, its limitations named "a
    single retrospective public dataset" and an imbalanced dataset, and its future work
    came from the conclusion: about 2,600 input tokens, 4 s.
  - U-Net has no limitations or future-work section, and both were reported as "Not stated
    in the paper", not guessed.
  - `crux --missing` made summaries for my 5 saved papers: 4 from the full text, 1 from the
    abstract only (no HTML version).
- **A bug a test caught:** `crux --missing` reported "2 paper(s) still without one" after
  filling both, because it counted a list loaded before the summaries were saved. It now
  asks the database again.
- The existing paste tests skip the summary step (they script only the verdict); the crux
  tests switch it on.

## Week 2, W2-6: the trace view and coverage (23 November 2026)

**Prompt:** "Start W2-6": a "Show trace" view on each card, and a coverage check of at
least 70% on core logic.

**What came back:**

- `AgentRun` and `AgentStep`. `papers/trace.py` saves every run (verdict, duplicate or
  error) with its steps, and describes each step in plain words ("Checked your library:
  not a duplicate. Closest saved paper 0.69 ...", "a score of 0.58 is unclear ...").
- Steps are collected through the loop's `on_step`, so a run that fails part-way keeps
  the steps it made.
- `GET /api/v1/papers/<id>/trace/`. A corrected paper still shows the model's run; a paper
  judged before traces were kept says so.
- "Show trace" on the card: the path in words, totals, and each step, with blocks marked.
- `coverage` with `fail_under = 70`.
- 14 new backend tests (319 in total), 3 new frontend tests (33), and a trace step in the
  Playwright test.

**What I changed or checked:**

- **Coverage: 95% overall, 99% for `agent` and `llm`.** The first report showed
  `judge_paper` at 0%: I had only ever run it live, though its output was the evidence for
  W2-5. It now has tests with the scripted model, which lifted the commands from 65% to
  85%. What stays uncovered only runs live: the real ChromaDB setup, and the printing in
  `crux` and `eval_candidates`.
- **Live, through the running backend:** pasting 2611.17712 judged it keep 0.78 (clear path,
  5 model calls, 7,737 tokens, 6.8 s), made its summary from the full text, and saved a
  trace of 5 tool steps. The model looked for corrections on its own, though it was not
  unsure.

## Week 3, W3-1: the supervisor and the digest worker (23 November 2026)

**Prompt:** "Start W3-1": a supervisor that reads a free-text request and routes it to the
judge and digest workers, with Pydantic hand-offs.

**What came back:** `agent/supervisor.py` (find arXiv ids in code, the router, the plan,
`run_supervisor`), `agent/digest.py` (ranking with a check and a by-score fallback),
`papers/ask.py` (the judge worker, recent kept papers), `POST /api/v1/ask/` and the `ask`
command. 37 new backend tests (356 in total).

**What I changed or checked, live on my saved papers:**

- The model first decided how many papers to mark "read first" and chose 1 for "which
  should I read first?". The number is now read by code ("top 3", "which 2", default 5).
- "Which 3 of these ..." marked 4: the number reader only knew "top/best/first N". It now
  also reads "which N", "pick N" and "N papers to read".
- A skipped paper (Cityscapes, 0.05) was marked "read first" when the number covered it.
  A skip is now never marked read first.
- The weekly digest marked only 1 paper, because its number was capped by the links in
  the request, and a digest has none.
- After the fixes, the ranking of four saved papers put MicroBT (0.90) first and
  Cityscapes last, and "What was new for me this week?" ranked my 5 kept papers with a
  reason for each.

## Week 3, W3-2: the Ask box on the page (23 November 2026)

**Prompt:** "Start W3-2": the supervisor on the page: paste several links and ask which to
read first, and the weekly digest.

**What came back:** one box (now a text area). A single link is judged directly; anything
else goes to `POST /api/v1/ask/`. The answer panel shows the reading order with "Read
first" marked, why, the summary, papers that failed, and a message for requests PaperScout
cannot do. The list is read again when new papers were judged. The Playwright stand-in
model answers the plan and ranking calls. 7 new frontend tests (40 in total) and a third
Playwright test.

**What I changed or checked:**

- **A bug in the page's link counter:** a full link and the same bare id counted as two
  papers, because the "arxiv.org/abs/" prefix was kept when comparing. Found by a test.
- Two words with no paper ("glioma segmentation") now go to the supervisor, which answers
  that PaperScout cannot do that, instead of the box refusing them as an invalid id. The
  browser test was changed to match.
- The browser tests share one database in a run, so the new test uses two new stand-in
  papers instead of the first test's.
- **Live, through the running backend:** "Which 2 of these should I read first?" with two
  new papers and one saved one took 161 s. MicroBT (saved, keep 0.90) and NanoNet (new,
  keep 0.78) were marked read first; "Answer or Defer?" (new, keep 0.62) came third. Both
  new papers took the unclear path. 69 s of the request was waiting for Groq's per-minute
  token limit, so for a demo the papers should be judged beforehand.

## Week 3: a labelling page for the eval (23 November 2026)

**Prompt:** label the eval papers faster than in Excel, before the 25 November deadline.

**What came back:** `/label/` (local development only): one paper at a time, Yes / No /
Skip with keyboard keys, a note, Undo, and progress. Answers are written into
`eval/candidates.csv` with an atomic rewrite (`evals/labelling.py`). 13 new tests (369 in
total).

**What I changed or checked:**

- **A queue bug a test caught:** the queue was rebuilt after every answer starting from the
  first group, so the page would have shown tumour papers again and again. It now starts
  from the group with the fewest labels.
- `order.index()` inside a sort key failed (a list being sorted is empty while it sorts);
  group positions are recorded first.
- Skip first showed the same paper again; skipped ids are now sent to the server and left
  out for the session.
- The labels are mine: I only viewed the page in the browser to check it, and answered
  nothing.

## Week 3: running the eval (23 to 25 November 2026)

**Prompt:** run the eval on my 49 labels: correction set, then held-out before and after
corrections, and report precision, recall, F1 and accuracy.

**What came back:** `evals/runner.py` (the three phases, a temporary memory per run,
results saved after every paper so a run can resume) and `manage.py run_eval` (Groq only,
`--pilot`, `--phase`, `--limit`, `--report`). 10 new tests.

**What I changed or checked:**

- **It stopped at 6 papers.** Groq's free tier allows 8,000 tokens a minute and one paper
  costs about 9,000 to 11,000, so Groq asked for waits of 3 to 9 minutes. The first fix
  waited and then restarted the whole paper, which spent its tokens again and never got
  past paper 7. Now the eval's provider waits inside the request (up to 15 minutes); the
  app still gives up after 30 seconds so Ollama can answer.
- **Cut to a pilot.** The full eval is 78 runs (about 800,000 tokens), which did not fit
  before the deadline. `--pilot`: the first 10 correction papers and 5 yes plus 5 no
  held-out papers, chosen by the file's order, not by results.
- **An overnight connection drop** was saved as an error for all 24 remaining runs, so a
  rerun would have skipped them. Model and fetch failures now stop the run without a
  record. I removed the 24 bad records by hand.
- **The result was not what I hoped:** held-out accuracy went from 6 of 9 to 4 of 10 after
  corrections. Only two decisions changed. I reported it as it came out rather than
  rerunning until it looked better. Reading the agent's reasons showed my labels were
  broader than my topic text, which is the next thing to fix (see `eval/README.md`).

## Week 3: strict labels and a second pilot (25 November 2026)

**Prompt:** my labels should only keep papers relevant to my research topic, brain tumour
detection and segmentation in MRI; switch the papers that do not fit and run the eval again.

**What came back:** a list of my 22 "yes" papers checked against that rule, for me to
decide. I decided on DART myself (no: BraTS is only one of its benchmarks). 13 labels
were changed to "no" with the labelling code's own save function, each with a note. The
split was made again, and the pilot was run again. The run-1 results are kept as
`*-broad-labels.*`.

**What I changed or checked:**

- **The rule came first, then the labels.** One rule for all 49 papers, before any new
  run, so the labels were not chosen to fit the results.
- **The pilot's correction set was unbalanced** with strict labels: the first 10
  correction papers had only 1 relevant paper. The pilot now takes up to half relevant
  (4 here), so the agent can be corrected both ways. 3 new tests.
- **Two more connection drops** during the run: both stopped cleanly with nothing
  recorded, thanks to the earlier fix, and the run resumed.
- **Result:** held-out accuracy went from 8 of 10 to 9 of 10 after corrections. One
  decision changed, from a wrong keep to a right skip. I report it as "moved the right
  way", not as proof that corrections work: it is one paper, and that paper took the
  clear path, where the corrections tool is not required.

## Week 3: the MCP server (25 November 2026)

**Prompt:** make PaperScout an MCP server, as planned in the proposal: my topic and reading
list as resources, search and one-paper lookup as tools, and the agent itself as a
`judge_paper` tool, so Claude Desktop can use my library.

**What came back:** `papers/mcp_server.py` (two resources, three tools, on the official
`mcp` SDK v2, as for RunBoard in Week 5a) and `manage.py mcp_server` (stdio). It reuses the
app's code: `judge_paper` calls the same `judge_and_save` as the page. 21 new tests through
a real MCP client in memory; one of them starts the command over stdio.

**What I changed or checked:**

- **The ORM inside an event loop.** The SDK runs tools as async functions, and Django
  refuses database calls from an event loop. Each tool reaches the database through
  `sync_to_async`; the tests run the client inside `async_to_sync`, so those calls run on
  the test's own thread and see its transaction.
- **Creating the server changed logging for the whole process.** `MCPServer()` sets up
  the root logger, and the other tests started printing every request log. The module now
  puts the root logger back as it was; the command sets up its own logging to stderr.
- **stdout must stay clean** over stdio. The stdio test starts `manage.py mcp_server` as a
  subprocess and fails if anything else is printed there.
- **Errors the model can act on** come back as tool errors with a plain message: not an
  arXiv id (with an example), a paper not saved (suggesting `judge_paper`), a model or
  fetch failure.
- Checked against my real library over stdio: the reading list, a search for "Grad-CAM
  explainability for brain tumour MRI" (it found the IDH glioma, explainable tumour
  classification and tumour MRI benchmark papers) and `get_paper` with its glance.

## Week 3: deployment (27 November 2026)

**Prompt:** deploy PaperScout so it runs outside my laptop, on a free host. I asked whether
Netlify would work too.

**What came back:** Netlify only hosts static pages and short functions, so the React page
would load but judging (30 to 60 seconds, with a database and ChromaDB) could not run.
A Hugging Face Space (Docker) runs the whole app in one container. A `Dockerfile`
that builds the React page and serves it from Django with WhiteNoise, my saved papers as
`deploy/seed.json`, deployment settings from the environment, and 6 tests.

**What I changed or checked:**

- **Docker Spaces turned out to be paid** when I made the Space, so I moved to Render's
  free web service, which builds the same `Dockerfile`. Two changes: gunicorn listens on
  Render's `$PORT`, and the allowed host is `.onrender.com`. I measured the app with the
  library and embedding model loaded at about 140 MB, inside the free 512 MB.
- **Render asked for a payment card** even with the free plan selected, so the Dockerfile
  stays ready for a host and I serve the demo from my laptop instead:
  `deploy/public_link.ps1` runs the app in production mode with waitress (gunicorn does not
  run on Windows) and opens a free Cloudflare quick tunnel. Checked from outside: the page
  and the API with the 9 seeded papers answered on the `trycloudflare.com` address.
  Windows PowerShell treated cloudflared's log lines on stderr as errors, so the script
  allows that before starting it.
- **Hugging Face shows a Space inside a frame** on huggingface.co, which Django's default
  `X-Frame-Options: DENY` blocks. `DJANGO_FRAME_ANCESTORS` replaces it with a
  Content-Security-Policy that allows only the listed sites. WhiteNoise answers before
  Django's middleware, so the page got no frame rule at all at first; it now adds the same
  rule itself (`config/frames.py`). Checked both in the response headers. Render does not
  use a frame, so there the page keeps `X-Frame-Options: DENY`.
- **Everything is made while building:** the database, the static files, the ChromaDB
  library and the embedding model, so the Space starts ready.
- **One gunicorn process,** so only one writer uses SQLite and ChromaDB, and a 5-minute
  timeout, because judging waits when Groq asks it to.
- Ran it in production mode on my laptop (`DJANGO_DEBUG=false`, the Dockerfile's build
  steps in a temporary folder): the page, the API with the 9 seeded papers, the admin's
  static files, and the labelling page hidden (404).

## Week 3: the full eval and a second model (27 and 28 November 2026)

**Prompt:** run the full eval (all 78 runs) with the strict labels, and the pilot on a
second model, as the proposal asks for two models.

**What came back:** the same `run_eval` command with `--results eval/results/full/` and,
for the second model, `GROQ_MODEL=qwen/qwen3.8-27b run_eval --pilot --results
eval/results/qwen/`. Groq counts its limits per model, so Qwen ran while gpt-oss-120b
waited for its daily limit.

**What I changed or checked:**

- **The daily limit, not the per-minute one, set the pace.** After 51 runs Groq asked for
  waits of 16 to 18 minutes, longer than the 15 the eval waits inside a request, and the
  wait barely shrank: the budget frees up 24 hours after the tokens were used. The command
  stops without recording the paper and resumes; a shell loop retried it every 5 minutes.
  My first loop gave up after about 3 hours, so I gave the second one 25 hours. Connection
  drops stopped it a few times too. It finished the next evening: 571,300 tokens, no failed
  runs.
- **The result on all 29 held-out papers:** before, recall 1.00 but 8 near-topic keeps
  (precision 0.38); after, 6 of those 8 became right skips and nothing changed the other
  way (precision 0.71, 27 of 29). I checked what the model sees: `search_library` returns
  the closest saved papers with their decision and reason, so the 20 correction-set papers
  saved with my labels reach every path, not only the unclear one. Four of the six changes
  took the clear path. So I credit the memory from the correction phase, not the two
  corrections alone.
- **What I do not claim:** one run per paper, and before and after ran on different days.
  6 of 6 changes in one direction would happen about 3% of the time by chance, but the
  size of the effect needs repeated runs.
- **Qwen** made the opposite mistake to gpt-oss-120b on the pilot: precision 1.00, recall
  0.80, 9 of 10 before and after. gpt-oss-120b stays the main model, because a missed paper
  costs a researcher more than an extra abstract.
- **A rounding detail:** the printed table showed precision 0.39 for 5 of 13 (0.385),
  because `summary.json` rounds to three places and the table rounds again. The docs and
  slides use 0.38.
