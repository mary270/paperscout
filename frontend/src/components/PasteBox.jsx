import { useState } from 'react'

import { pastePaper } from '../api.js'

export default function PasteBox({ onJudged }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function submit(event) {
    event.preventDefault()
    const value = text.trim()
    if (!value) {
      setError('Paste an arXiv link or id, for example 2401.12345.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      const paper = await pastePaper(value)
      setText('')
      onJudged(paper)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="mx-auto w-full max-w-2xl" noValidate>
      <label htmlFor="paper" className="sr-only">
        arXiv link or id
      </label>
      <div className="flex flex-col gap-3 sm:flex-row">
        <input
          id="paper"
          name="paper"
          type="text"
          inputMode="url"
          autoComplete="off"
          placeholder="Paste an arXiv link, e.g. https://arxiv.org/abs/2611.13912"
          value={text}
          onChange={(event) => setText(event.target.value)}
          disabled={busy}
          aria-invalid={error ? 'true' : undefined}
          aria-describedby={error ? 'paste-error' : busy ? 'paste-status' : undefined}
          className="min-w-0 flex-1 rounded-full border border-line bg-paper px-5 py-3 text-base text-ink placeholder:text-muted/70 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={busy}
          className="rounded-full bg-accent px-6 py-3 text-base font-semibold text-white transition hover:bg-accent/90 focus-visible:ring-2 focus-visible:ring-accent/40 focus-visible:ring-offset-2 focus-visible:outline-none disabled:cursor-wait disabled:opacity-70"
        >
          {busy ? 'Judging…' : 'Judge paper'}
        </button>
      </div>
      {busy && (
        <p id="paste-status" role="status" className="mt-3 text-sm text-muted">
          Fetching the paper from arXiv and asking the model. This takes a few seconds.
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
