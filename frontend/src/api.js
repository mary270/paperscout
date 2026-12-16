// Calls to the Django API. Paths start with /api, which Vite forwards to Django in
// development (vite.config.js). In the read-only demo build they read a snapshot (demo.js).

import { DEMO, demoFetch } from './demo.js'

export const NOT_RUNNING =
  'Cannot reach the PaperScout API. Is the backend running (python manage.py runserver 8020)?'

// The body as JSON, or null when it is not JSON (Vite's own 502 page when Django is down,
// or another server's 404 page).
async function readJson(response) {
  return response.json().catch(() => null)
}

async function send(url, options) {
  if (DEMO) {
    return demoFetch(url, options)
  }
  try {
    return await fetch(url, options)
  } catch {
    throw new Error(NOT_RUNNING)
  }
}

export async function getHealth() {
  const response = await send('/api/v1/health/')
  const body = await readJson(response)
  if (body?.database === 'unavailable') {
    throw new Error('The API is up, but it cannot reach its database.')
  }
  if (!response.ok || body?.status !== 'ok') {
    throw new Error(NOT_RUNNING)
  }
  return body
}

// One page of saved papers. `url` is the API's "next" link when loading more.
export async function listPapers({ decision = 'all', url } = {}) {
  const query = decision === 'all' ? '' : `?decision=${decision}`
  const response = await send(url ?? `/api/v1/papers/${query}`)
  const body = await readJson(response)
  if (!response.ok || !Array.isArray(body?.results)) {
    throw new Error(body?.error ?? NOT_RUNNING)
  }
  return body
}

// Judge a pasted arXiv id or link. Resolves to the saved paper (with already_saved), or
// rejects with the API's own message.
export async function pastePaper(text) {
  const response = await send('/api/v1/papers/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paper: text }),
  })
  const body = await readJson(response)
  if (body === null) {
    throw new Error(NOT_RUNNING)
  }
  if (!response.ok) {
    throw new Error(body.error ?? `The API answered ${response.status}.`)
  }
  return body
}

// The research topic papers are judged against.
export async function getTopic() {
  const response = await send('/api/v1/topic/')
  const body = await readJson(response)
  if (!response.ok || typeof body?.text !== 'string') {
    throw new Error(body?.error ?? NOT_RUNNING)
  }
  return body
}

export async function saveTopic(text) {
  const response = await send('/api/v1/topic/', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  })
  const body = await readJson(response)
  if (body === null) {
    throw new Error(NOT_RUNNING)
  }
  if (!response.ok) {
    throw new Error(body.error ?? `The API answered ${response.status}.`)
  }
  return body
}

// Tell PaperScout a verdict was wrong. Resolves to the paper with its corrected verdict.
export async function correctPaper(id, decision, note) {
  const response = await send(`/api/v1/papers/${id}/correct/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, note }),
  })
  const body = await readJson(response)
  if (body === null) {
    throw new Error(NOT_RUNNING)
  }
  if (!response.ok) {
    throw new Error(body.error ?? `The API answered ${response.status}.`)
  }
  return body
}

// Make (or remake) the paper at a glance for a saved paper.
export async function makeCrux(id) {
  const response = await send(`/api/v1/papers/${id}/crux/`, { method: 'POST' })
  const body = await readJson(response)
  if (body === null) {
    throw new Error(NOT_RUNNING)
  }
  if (!response.ok) {
    throw new Error(body.error ?? `The API answered ${response.status}.`)
  }
  return body
}

// Every step of the agent run behind a paper's verdict.
export async function getTrace(id) {
  const response = await send(`/api/v1/papers/${id}/trace/`)
  const body = await readJson(response)
  if (body === null) {
    throw new Error(NOT_RUNNING)
  }
  if (!response.ok) {
    throw new Error(body.error ?? `The API answered ${response.status}.`)
  }
  return body
}

// A request in plain words: the supervisor judges any papers in it, then ranks them or
// writes the digest. Can take a few minutes when many papers are new.
export async function askPaperScout(request) {
  const response = await send('/api/v1/ask/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ request }),
  })
  const body = await readJson(response)
  if (body === null) {
    throw new Error(NOT_RUNNING)
  }
  if (!response.ok) {
    throw new Error(body.error ?? `The API answered ${response.status}.`)
  }
  return body
}
