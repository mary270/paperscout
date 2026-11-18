import { render, screen } from '@testing-library/react'
import { vi } from 'vitest'

import App from './App.jsx'

function stubFetch(implementation) {
  vi.stubGlobal('fetch', vi.fn(implementation))
}

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

test('shows the API as connected when health answers ok', async () => {
  stubFetch(async () => jsonResponse(200, { status: 'ok', database: 'ok' }))

  render(<App />)

  expect(await screen.findByText(/API connected/)).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/api/v1/health/')
})

test('says how to start the backend when the API cannot be reached', async () => {
  stubFetch(async () => {
    throw new TypeError('Failed to fetch')
  })

  render(<App />)

  expect(await screen.findByRole('alert')).toHaveTextContent(/Is the backend running/)
})

test('treats the proxy error page (not JSON) as the backend being down', async () => {
  stubFetch(async () => new Response('Bad Gateway', { status: 502 }))

  render(<App />)

  expect(await screen.findByRole('alert')).toHaveTextContent(/Is the backend running/)
})

test('treats a 404 from another server on the port as PaperScout not running', async () => {
  stubFetch(async () => new Response('<h1>Not Found</h1>', { status: 404 }))

  render(<App />)

  expect(await screen.findByRole('alert')).toHaveTextContent(/runserver 8020/)
})

test('says when the API is up but its database is not', async () => {
  stubFetch(async () => jsonResponse(503, { status: 'error', database: 'unavailable' }))

  render(<App />)

  expect(await screen.findByRole('alert')).toHaveTextContent(/cannot reach its database/)
})
