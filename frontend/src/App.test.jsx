import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'

import App from './App.jsx'

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makePaper(id, overrides = {}) {
  return {
    id,
    arxiv_id: `2611.0000${id}`,
    version: 1,
    title: `Paper number ${id}`,
    authors: ['Ada Example', 'Ben Sample', 'Cy Third', 'Di Fourth'],
    abstract: 'An abstract.',
    primary_category: 'eess.IV',
    categories: ['eess.IV'],
    published: '2026-11-10T12:00:00Z',
    abs_url: `https://arxiv.org/abs/2611.0000${id}v1`,
    pdf_url: `https://arxiv.org/pdf/2611.0000${id}v1`,
    created_at: '2026-11-20T10:00:00Z',
    verdict: {
      id,
      decision: 'keep',
      score: 0.92,
      reason: 'Glioma segmentation in MRI, which is the research topic.',
      provider: 'groq',
      model: 'openai/gpt-oss-120b',
      attempts: 1,
      input_tokens: 800,
      output_tokens: 200,
      latency_ms: 1500,
      created_at: '2026-11-20T10:00:00Z',
    },
    ...overrides,
  }
}

const skipped = (id) =>
  makePaper(id, {
    title: `Skipped paper ${id}`,
    verdict: { ...makePaper(id).verdict, decision: 'skip', score: 0.05, reason: 'Street scenes, not MRI.' },
  })

function page(results, next = null) {
  return { count: results.length, next, previous: null, results }
}

// A fake API: `routes` maps "METHOD path" to a function returning a Response.
function stubApi(routes) {
  const calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url, options = {}) => {
      const method = options.method ?? 'GET'
      calls.push({ method, url, body: options.body && JSON.parse(options.body) })
      const route = routes[`${method} ${url}`]
      if (!route) throw new TypeError(`No route for ${method} ${url}`)
      return route()
    }),
  )
  return calls
}

const healthy = { 'GET /api/v1/health/': () => jsonResponse(200, { status: 'ok', database: 'ok' }) }

describe('API status', () => {
  test('shows the API as connected', async () => {
    stubApi({ ...healthy, 'GET /api/v1/papers/': () => jsonResponse(200, page([])) })

    render(<App />)

    expect(await screen.findByText(/API connected/)).toBeInTheDocument()
  })

  test('says how to start the backend when it cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )

    render(<App />)

    const alerts = await screen.findAllByRole('alert')
    expect(alerts[0]).toHaveTextContent(/runserver 8020/)
  })

  test('treats a 404 from another server on the port as PaperScout not running', async () => {
    stubApi({
      'GET /api/v1/health/': () => new Response('<h1>Not Found</h1>', { status: 404 }),
      'GET /api/v1/papers/': () => new Response('<h1>Not Found</h1>', { status: 404 }),
    })

    render(<App />)

    const alerts = await screen.findAllByRole('alert')
    expect(alerts.length).toBe(2)
    alerts.forEach((alert) => expect(alert).toHaveTextContent(/runserver 8020/))
  })

  test('says when the API is up but its database is not', async () => {
    stubApi({
      'GET /api/v1/health/': () => jsonResponse(503, { status: 'error', database: 'unavailable' }),
      'GET /api/v1/papers/': () => jsonResponse(200, page([])),
    })

    render(<App />)

    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot reach its database/)
  })
})

describe('reading list', () => {
  test('shows each saved paper with its verdict', async () => {
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([makePaper(1), skipped(2)])),
    })

    render(<App />)

    const cards = await screen.findAllByRole('article')
    expect(cards).toHaveLength(2)
    const first = within(cards[0])
    expect(first.getByText('Keep')).toBeInTheDocument()
    expect(first.getByText('0.92')).toBeInTheDocument()
    expect(first.getByRole('link', { name: 'Paper number 1' })).toHaveAttribute(
      'href',
      'https://arxiv.org/abs/2611.00001v1',
    )
    expect(first.getByText(/Ada Example, Ben Sample, Cy Third et al\./)).toBeInTheDocument()
    expect(first.getByText(/Glioma segmentation in MRI/)).toBeInTheDocument()
    expect(first.getByText(/Judged by groq \(openai\/gpt-oss-120b\), 1.5 s/)).toBeInTheDocument()
    expect(within(cards[1]).getByText('Skip')).toBeInTheDocument()
    expect(screen.getByText('2 papers')).toBeInTheDocument()
  })

  test('says what to do when the list is empty', async () => {
    stubApi({ ...healthy, 'GET /api/v1/papers/': () => jsonResponse(200, page([])) })

    render(<App />)

    expect(await screen.findByText(/Paste an arXiv link above/)).toBeInTheDocument()
  })

  test('filters by keep or skip through the API', async () => {
    const calls = stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([makePaper(1), skipped(2)])),
      'GET /api/v1/papers/?decision=skip': () => jsonResponse(200, page([skipped(2)])),
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findAllByRole('article')

    await user.click(screen.getByRole('button', { name: 'Skip' }))

    await waitFor(() => expect(screen.getAllByRole('article')).toHaveLength(1))
    expect(screen.getByText('Skipped paper 2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Skip' })).toHaveAttribute('aria-pressed', 'true')
    expect(calls.map((c) => c.url)).toContain('/api/v1/papers/?decision=skip')
  })

  test('loads the next page', async () => {
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () =>
        jsonResponse(200, { ...page([makePaper(1)], '/api/v1/papers/?page=2'), count: 2 }),
      'GET /api/v1/papers/?page=2': () => jsonResponse(200, { ...page([makePaper(2)]), count: 2 }),
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findAllByRole('article')

    await user.click(screen.getByRole('button', { name: 'Load more' }))

    await waitFor(() => expect(screen.getAllByRole('article')).toHaveLength(2))
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  })
})

describe('paste box', () => {
  test('judges a pasted link and puts the new paper first', async () => {
    const calls = stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([skipped(2)])),
      'POST /api/v1/papers/': () => jsonResponse(201, { ...makePaper(7), already_saved: false }),
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findAllByRole('article')

    await user.type(screen.getByLabelText('arXiv links or a question'), 'https://arxiv.org/abs/2611.00007')
    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    await waitFor(() => expect(screen.getAllByRole('article')).toHaveLength(2))
    expect(screen.getAllByRole('article')[0]).toHaveTextContent('Paper number 7')
    expect(screen.getByText('2 papers')).toBeInTheDocument()
    expect(screen.getByLabelText('arXiv links or a question')).toHaveValue('')
    expect(calls.find((c) => c.method === 'POST').body).toEqual({
      paper: 'https://arxiv.org/abs/2611.00007',
    })
  })

  test('shows that it is working while the model judges', async () => {
    let finish
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([])),
      'POST /api/v1/papers/': () =>
        new Promise((resolve) => {
          finish = () => resolve(jsonResponse(201, { ...makePaper(7), already_saved: false }))
        }),
    })
    const user = userEvent.setup()
    render(<App />)

    await user.type(screen.getByLabelText('arXiv links or a question'), '2611.00007')
    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    expect(screen.getByRole('button', { name: 'Judging…' })).toBeDisabled()
    expect(screen.getByRole('status')).toHaveTextContent(/asking the model/)
    finish()
    expect(await screen.findByRole('button', { name: 'Judge paper' })).toBeEnabled()
  })

  test('says when a paper is already in the list, without adding it twice', async () => {
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([makePaper(1)])),
      'POST /api/v1/papers/': () => jsonResponse(200, { ...makePaper(1), already_saved: true }),
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findAllByRole('article')

    await user.type(screen.getByLabelText('arXiv links or a question'), '2611.00001')
    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    expect(await screen.findByText(/Already in your reading list/)).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(1)
    expect(screen.getByText('1 paper')).toBeInTheDocument()
  })

  test('says when a pasted paper is a near-copy of a saved one', async () => {
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([makePaper(1)])),
      'POST /api/v1/papers/': () =>
        jsonResponse(200, {
          ...makePaper(1),
          already_saved: true,
          duplicate: { pasted_arxiv_id: '2611.09999', pasted_title: 'Paper number 1', similarity: 0.973 },
        }),
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findAllByRole('article')

    await user.type(screen.getByLabelText('arXiv links or a question'), '2611.09999')
    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    expect(
      await screen.findByText(
        '2611.09999 looks like a copy of “Paper number 1” in your reading list (similarity 0.97), so it was not judged again.',
      ),
    ).toBeInTheDocument()
    expect(screen.getAllByRole('article')).toHaveLength(1)
  })

  test('shows the API error and keeps the text to fix', async () => {
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([])),
      'POST /api/v1/papers/': () =>
        jsonResponse(400, {
          error: 'arXiv has no paper with id 2611.99999.',
          kind: 'fetch_failed',
        }),
    })
    const user = userEvent.setup()
    render(<App />)

    await user.type(screen.getByLabelText('arXiv links or a question'), '2611.99999')
    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('arXiv has no paper with id 2611.99999')
    expect(screen.getByLabelText('arXiv links or a question')).toHaveValue('2611.99999')
    expect(screen.getByLabelText('arXiv links or a question')).toHaveAttribute('aria-invalid', 'true')
  })

  test('asks for a link instead of sending an empty paste', async () => {
    const calls = stubApi({ ...healthy, 'GET /api/v1/papers/': () => jsonResponse(200, page([])) })
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Paste an arXiv link')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  test('a new keep does not appear while showing only skipped papers', async () => {
    stubApi({
      ...healthy,
      'GET /api/v1/papers/': () => jsonResponse(200, page([])),
      'GET /api/v1/papers/?decision=skip': () => jsonResponse(200, page([skipped(2)])),
      'POST /api/v1/papers/': () => jsonResponse(201, { ...makePaper(7), already_saved: false }),
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: 'Skip' }))
    await screen.findByText('Skipped paper 2')

    await user.type(screen.getByLabelText('arXiv links or a question'), '2611.00007')
    await user.click(screen.getByRole('button', { name: 'Judge paper' }))

    await waitFor(() => expect(screen.getByLabelText('arXiv links or a question')).toHaveValue(''))
    expect(screen.getAllByRole('article')).toHaveLength(1)
  })
})
