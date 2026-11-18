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
    return <p className="text-sm text-slate-500">Checking the API…</p>
  }
  if (state.kind === 'error') {
    return (
      <p role="alert" className="text-sm text-red-700 dark:text-red-400">
        {state.message}
      </p>
    )
  }
  return (
    <p className="text-sm text-emerald-700 dark:text-emerald-400">
      <span aria-hidden="true">●</span> API connected
    </p>
  )
}

export default function App() {
  return (
    <div className="mx-auto max-w-3xl px-4 py-10">
      <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div>
          <h1 className="text-2xl font-semibold">PaperScout</h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Keep or skip new arXiv papers for your research topic, with a reason.
          </p>
        </div>
        <ApiStatus />
      </header>

      <main className="py-8">
        <p className="text-slate-600 dark:text-slate-400">
          The paste box and reading list come in the next step.
        </p>
      </main>
    </div>
  )
}
