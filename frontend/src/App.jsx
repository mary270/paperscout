import { useEffect, useState } from 'react'

import { getHealth } from './api.js'

function ApiStatus() {
  const [state, setState] = useState({ kind: 'loading' })

  useEffect(() => {
    let active = true
    getHealth()
      .then(() => active && setState({ kind: 'ok' }))
      .catch((error) => active && setState({ kind: 'error', message: error.message }))
    return () => {
      active = false
    }
  }, [])

  if (state.kind === 'loading') {
    return <p className="text-sm text-muted">Checking the API…</p>
  }
  if (state.kind === 'error') {
    return (
      <p
        role="alert"
        className="mx-auto max-w-xl rounded-2xl border border-bad/20 bg-bad/5 px-5 py-3 text-base text-bad"
      >
        {state.message}
      </p>
    )
  }
  return (
    <p className="inline-flex items-center gap-2 rounded-full bg-accent-soft px-4 py-1.5 text-sm text-accent">
      <span aria-hidden="true" className="size-2 rounded-full bg-accent" /> API connected
    </p>
  )
}

export default function App() {
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex max-w-5xl items-center justify-between px-4 py-6 sm:px-8">
        <a href="/" className="flex items-center gap-2 text-ink no-underline">
          <span
            aria-hidden="true"
            className="grid size-9 place-items-center rounded-lg bg-accent font-heading text-sm font-semibold text-white"
          >
            PS
          </span>
          <span className="font-heading text-xl font-medium tracking-tight">PaperScout</span>
        </a>
      </header>

      <main className="mx-auto max-w-3xl px-4 pt-12 pb-20 text-center sm:px-8 sm:pt-20">
        <h1 className="text-4xl leading-tight sm:text-6xl">
          Keep or skip new arXiv papers, with a reason
        </h1>
        <p className="mx-auto mt-6 max-w-xl text-lg text-muted sm:text-xl">
          Paste a link and PaperScout judges the paper against your research topic. Correct a
          verdict, and similar papers are judged better next time.
        </p>

        <div className="mt-10">
          <ApiStatus />
        </div>

        <p className="mt-16 text-base text-muted">
          The paste box and reading list come in the next step.
        </p>
      </main>
    </div>
  )
}
