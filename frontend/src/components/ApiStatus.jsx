import { useEffect, useState } from 'react'

import { getHealth } from '../api.js'
import { DEMO } from '../demo.js'

export default function ApiStatus() {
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
        className="rounded-2xl border border-bad/20 bg-bad/5 px-4 py-2 text-sm text-bad"
      >
        {state.message}
      </p>
    )
  }
  return (
    <p className="inline-flex items-center gap-2 rounded-full bg-accent-soft px-3 py-1 text-sm text-accent">
      <span aria-hidden="true" className="size-2 rounded-full bg-accent" />{' '}
      {DEMO ? 'Read-only demo' : 'API connected'}
    </p>
  )
}
