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
