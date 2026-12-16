import { useState } from 'react'

import { getTrace } from '../api.js'

// How each kind of step looks. Tool steps are what the agent did; model steps (the model
// deciding what to do next) are shown smaller; blocks are the rules at work.
const STYLES = {
  model: { mark: '·', className: 'text-muted text-xs' },
  ok: { mark: '✓', className: 'text-ink' },
  accepted: { mark: '★', className: 'font-semibold text-good' },
  blocked: { mark: '⛔', className: 'text-bad' },
  invalid: { mark: '!', className: 'text-bad' },
  error: { mark: '!', className: 'text-bad' },
  switch: { mark: '↪', className: 'text-accent' },
}

const PATHS = {
  clear: 'Clear: it was sure after reading the paper, your topic and your library.',
  unclear: 'Unclear: it was unsure, so it checked your corrections and saved papers first.',
  duplicate: 'Duplicate: the paper was already in your library.',
}

function totals(run) {
  const parts = [
    `${run.model_calls} model calls`,
    `${run.tool_calls} tool calls`,
    `${(run.input_tokens + run.output_tokens).toLocaleString('en-GB')} tokens`,
    `${(run.latency_ms / 1000).toFixed(1)} s`,
  ]
  if (run.rate_limit_wait_ms) {
    parts.push(`${(run.rate_limit_wait_ms / 1000).toFixed(1)} s of it waiting for the rate limit`)
  }
  return parts.join(' · ')
}

export default function TraceView({ paperId }) {
  const [open, setOpen] = useState(false)
  const [run, setRun] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  async function toggle() {
    if (open) {
      setOpen(false)
      return
    }
    setOpen(true)
    if (run) return
    setLoading(true)
    setError(null)
    try {
      setRun(await getTrace(paperId))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="mt-3">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className="text-sm text-accent hover:underline"
      >
        {open ? 'Hide trace' : 'Show trace'}
      </button>
      {open && (
        <div className="mt-2 rounded-2xl border border-line px-4 py-3">
          {loading && <p className="text-sm text-muted">Loading the trace…</p>}
          {error && (
            <p role="alert" className="text-sm text-bad">
              {error}
            </p>
          )}
          {run && (
            <>
              <p className="text-sm font-semibold">{PATHS[run.path] ?? run.outcome}</p>
              <p className="mt-1 text-xs text-muted">{totals(run)}</p>
              <ol className="mt-3 space-y-1.5" aria-label="Agent steps">
                {run.steps.map((step) => {
                  const style = STYLES[step.status] ?? STYLES.ok
                  return (
                    <li
                      key={step.position}
                      className={`flex gap-2 text-sm ${style.className}`}
                      data-status={step.status}
                    >
                      <span aria-hidden="true" className="w-4 shrink-0 text-center">
                        {style.mark}
                      </span>
                      <span>
                        {step.kind === 'tool' && (
                          <code className="mr-1 rounded bg-ink/5 px-1 text-xs">{step.name}</code>
                        )}
                        {step.summary}
                      </span>
                    </li>
                  )
                })}
              </ol>
            </>
          )}
        </div>
      )}
    </div>
  )
}
