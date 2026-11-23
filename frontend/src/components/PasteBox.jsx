import { useEffect, useState } from 'react'

import { askPaperScout, pastePaper } from '../api.js'
import { countPapers, isSingleLink } from '../links.js'

function Elapsed() {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])
  return <span className="tabular-nums">{seconds} s</span>
}

export default function PasteBox({ onJudged, onAsked }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(null) // null, 'judge' or 'ask'
  const [error, setError] = useState(null)

  const single = isSingleLink(text)
  const papers = countPapers(text)

  async function submit(event) {
    event?.preventDefault()
    const value = text.trim()
    if (!value) {
      setError('Paste an arXiv link, or several links and a question.')
      return
    }
    const mode = isSingleLink(value) ? 'judge' : 'ask'
    setBusy(mode)
    setError(null)
    try {
      if (mode === 'judge') {
        onJudged(await pastePaper(value))
      } else {
        onAsked(await askPaperScout(value))
      }
      setText('')
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(null)
    }
  }

  function onKeyDown(event) {
    // Enter sends, as in a chat box; Shift+Enter adds a new line.
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      if (!busy) submit()
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto w-full max-w-2xl" noValidate>
      <label htmlFor="paper" className="sr-only">
        arXiv links or a question
      </label>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <textarea
          id="paper"
          name="paper"
          rows={text.includes('\n') || text.length > 70 ? 4 : 1}
          autoComplete="off"
          placeholder="Paste an arXiv link, or several links and ask: which should I read first?"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
          disabled={Boolean(busy)}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={error ? 'paste-error' : busy ? 'paste-status' : 'paste-help'}
          className="min-w-0 flex-1 resize-none rounded-3xl border border-line bg-paper px-5 py-3 text-base text-ink placeholder:text-muted/70 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={Boolean(busy)}
          className="rounded-full bg-accent px-6 py-3 text-base font-semibold whitespace-nowrap text-white transition hover:bg-accent/90 focus-visible:ring-2 focus-visible:ring-accent/40 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-wait disabled:opacity-70"
        >
          {busy === 'judge' ? 'Judging…' : busy === 'ask' ? 'Working…' : single || !text.trim() ? 'Judge paper' : 'Ask PaperScout'}
        </button>
      </div>
      {!busy && !error && (
        <p id="paste-help" className="mt-2 text-xs text-muted">
          {papers > 1
            ? `${papers} papers found. PaperScout will judge each one, then rank them.`
            : 'Try: "Which 3 of these should I read first?" with links, or "What was new for me this week?"'}
        </p>
      )}
      {busy === 'judge' && (
        <p id="paste-status" role="status" className="mt-3 text-sm text-muted">
          Fetching the paper from arXiv and asking the model. This takes a few seconds.
        </p>
      )}
      {busy === 'ask' && (
        <p id="paste-status" role="status" className="mt-3 text-sm text-muted">
          Reading your request
          {papers > 0 &&
            ` and judging ${papers} paper${papers > 1 ? 's' : ''} (papers already in your list are instant; new ones take about 10 to 20 s each)`}
          . <Elapsed />
        </p>
      )}
      {error && (
        <p id="paste-error" role="alert" className="mt-3 text-sm text-bad">
          {error}
        </p>
      )}
    </form>
  )
}
