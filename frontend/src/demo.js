// Read-only demo mode for a static host (Netlify): built with VITE_DEMO=true, the page reads
// a snapshot of my saved papers from public/demo/*.json instead of calling Django. Judging,
// corrections, the topic editor and the Ask box need the agent and a Groq key, so they
// answer with DEMO_NOTE.

export const DEMO = import.meta.env.VITE_DEMO === 'true'

export const CODE_URL = 'https://github.com/mary270/paperscout'

export const DEMO_NOTE =
  'This is a read-only demo of my saved papers. Judging new papers, corrections and the ' +
  'Ask box need the agent and a model key, so they run on my laptop. The code is on GitHub.'

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

// The snapshot file for a GET request, or null when the demo has none.
function snapshotFile(url) {
  const { pathname, searchParams } = new URL(url, window.location.origin)
  if (pathname === '/api/v1/health/') return 'health.json'
  if (pathname === '/api/v1/topic/') return 'topic.json'
  if (pathname === '/api/v1/papers/') {
    const decision = searchParams.get('decision')
    return ['keep', 'skip'].includes(decision) ? `papers-${decision}.json` : 'papers-all.json'
  }
  const trace = pathname.match(/^\/api\/v1\/papers\/(\d+)\/trace\/$/)
  if (trace) return `trace-${trace[1]}.json`
  return null
}

export async function demoFetch(url, options = {}) {
  const method = (options.method ?? 'GET').toUpperCase()
  if (method !== 'GET') {
    return jsonResponse(403, { error: DEMO_NOTE })
  }
  const file = snapshotFile(url)
  const response = file ? await fetch(`/demo/${file}`) : null
  if (!response?.ok) {
    const error = url.includes('/trace/')
      ? 'This paper was judged before PaperScout kept traces.'
      : 'This demo has no saved data for that.'
    return jsonResponse(404, { error })
  }
  return response
}
