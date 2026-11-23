import { useState } from 'react'

import { makeCrux } from '../api.js'

const POINTS = [
  ['problem', 'Research problem'],
  ['research_gap', 'Research gap'],
  ['approach', 'What it does'],
  ['results', 'Results'],
  ['limitations', 'Limitations'],
  ['future_work', 'Future work'],
]

const SOURCE_LABELS = {
  abstract: 'abstract',
  introduction: 'introduction',
  research_gap: 'introduction',
  discussion: 'discussion',
  conclusion: 'conclusion',
  limitations: 'limitations',
  future_work: 'future work',
}

// The paper at a glance: problem, gap, approach, results, limitations and future work,
// each with the part of the paper it came from. Open for a paper just judged.
export default function PaperGlance({ paper, open = false, onUpdated }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function make() {
    setBusy(true)
    setError(null)
    try {
      onUpdated(await makeCrux(paper.id))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  if (!paper.crux) {
    return (
      <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
        <button
          type="button"
          onClick={make}
          disabled={busy}
          className="rounded-full border border-line px-3 py-1 text-muted hover:border-accent hover:text-accent disabled:opacity-60"
        >
          {busy ? 'Reading the paper…' : 'Show the paper at a glance'}
        </button>
        {(error || paper.crux_error) && (
          <span role="alert" className="text-bad">
            {error || `Could not make it last time: ${paper.crux_error}`}
          </span>
        )}
      </div>
    )
  }

  return (
    <details open={open} className="group mt-4 rounded-2xl bg-accent-soft/40 px-4 py-3">
      <summary className="cursor-pointer text-sm font-semibold text-accent">
        Paper at a glance
        <span className="ml-2 font-normal text-muted">
          {paper.crux_basis === 'full_text'
            ? 'from the introduction, conclusion and abstract'
            : 'from the abstract only (no full text on arXiv)'}
        </span>
      </summary>
      <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-[10rem_1fr]">
        {POINTS.map(([name, label]) => {
          const point = paper.crux[name]
          const stated = point && point.source !== 'not_stated'
          return (
            <div key={name} className="contents">
              <dt className="font-semibold">{label}</dt>
              <dd className={stated ? '' : 'text-muted italic'}>
                {stated ? point.text : 'Not stated in the paper.'}
                {stated && (
                  <span className="ml-2 rounded-full bg-paper px-2 py-0.5 text-xs text-muted">
                    {SOURCE_LABELS[point.source] ?? point.source}
                  </span>
                )}
              </dd>
            </div>
          )
        })}
      </dl>
    </details>
  )
}
