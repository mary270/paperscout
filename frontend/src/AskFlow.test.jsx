import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'

import App from './App.jsx'

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makePaper(id, decision = 'keep', score = 0.92) {
  return {
    id,
    arxiv_id: `2611.0000${id}`,
    title: `Paper number ${id}`,
    authors: ['Ada Example'],
    primary_category: 'eess.IV',
    published: '2026-11-10T12:00:00Z',
    abs_url: `https://arxiv.org/abs/2611.0000${id}v1`,
    verdict: { id, source: 'model', decision, score, reason: 'A reason.', provider: 'groq',
               model: 'm', attempts: 4, latency_ms: 1000, path: 'clear', run_id: 'r' },
    model_verdict: null,
    crux: null,
  }
}

const page = (results) => ({ count: results.length, next: null, previous: null, results })

const rankBody = {
  plan: { intent: 'rank', papers: ['2611.00001', '2611.00002', '2611.00007'], understood: 'Wants an order.',
          decided_by: 'model', workers: ['judge', 'digest'], note: '', days: 7, top: 5 },
  results: [
    { pasted: '2611.00001', status: 'already_saved', error: '', paper: makePaper(1) },
    { pasted: '2611.00002', status: 'judged', error: '', paper: makePaper(2, 'skip', 0.05) },
    { pasted: '2611.00007', status: 'failed', error: 'arXiv has no paper with id 2611.00007.', paper: null },
  ],
  ranking: {
    summary: 'Start with the glioma paper.',
    by_model: true,
    problem: '',
    order: [
      { rank: 1, read_first: true, why: 'Directly on your topic.', paper: makePaper(1) },
      { rank: 2, read_first: false, why: 'Street scenes, not MRI.', paper: makePaper(2, 'skip', 0.05) },
    ],
  },
  events: [],
  input_tokens: 0,
  output_tokens: 0,
}

function stubApi(askAnswer) {
  const calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url, options = {}) => {
      const method = options.method ?? 'GET'
      calls.push({ method, url, body: options.body && JSON.parse(options.body) })
      if (url === '/api/v1/health/') return jsonResponse(200, { status: 'ok', database: 'ok' })
      if (url === '/api/v1/topic/') return jsonResponse(200, { text: 'Brain tumours in MRI.', is_default: true })
      if (url.startsWith('/api/v1/papers/') && method === 'GET') return jsonResponse(200, page([]))
      if (url === '/api/v1/ask/') return askAnswer()
      throw new TypeError(`No route for ${method} ${url}`)
    }),
  )
  return calls
}

const BOX = 'arXiv links or a question'

test('several links go to the supervisor and come back in reading order', async () => {
  const calls = stubApi(() => jsonResponse(200, rankBody))
  const user = userEvent.setup()
  render(<App />)

  await user.type(screen.getByLabelText(BOX), 'Which first? 2611.00001 2611.00002 2611.00007')
  expect(screen.getByText('3 papers found. PaperScout will judge each one, then rank them.')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ask PaperScout' }))

  const items = within(await screen.findByRole('list', { name: 'Reading order' })).getAllByRole('listitem')
  expect(items).toHaveLength(2)
  expect(within(items[0]).getByText('Read first')).toBeInTheDocument()
  expect(within(items[0]).getByText('Paper number 1')).toBeInTheDocument()
  expect(within(items[1]).queryByText('Read first')).not.toBeInTheDocument()
  expect(screen.getByText('Start with the glioma paper.')).toBeInTheDocument()
  expect(screen.getByText(/1 could not be judged/)).toBeInTheDocument()
  expect(screen.getByText(/arXiv has no paper with id 2611.00007/)).toBeInTheDocument()
  expect(calls.find((c) => c.url === '/api/v1/ask/').body).toEqual({
    request: 'Which first? 2611.00001 2611.00002 2611.00007',
  })
  // A paper was judged now, so the reading list is read again.
  expect(calls.filter((c) => c.url === '/api/v1/papers/').length).toBeGreaterThanOrEqual(2)
})

test('Enter sends and shows that it is working', async () => {
  let finish
  stubApi(() => new Promise((resolve) => {
    finish = () => resolve(jsonResponse(200, rankBody))
  }))
  const user = userEvent.setup()
  render(<App />)

  await user.type(screen.getByLabelText(BOX), '2611.00001 2611.00002{Enter}')

  expect(screen.getByRole('status')).toHaveTextContent('judging 2 papers')
  expect(screen.getByRole('button', { name: 'Working…' })).toBeDisabled()
  finish()
  expect(await screen.findByRole('list', { name: 'Reading order' })).toBeInTheDocument()
})

test('the weekly digest and an empty week', async () => {
  const digest = { ...rankBody, plan: { ...rankBody.plan, intent: 'digest', papers: [] }, results: [] }
  let body = digest
  stubApi(() => jsonResponse(200, body))
  const user = userEvent.setup()
  render(<App />)

  await user.type(screen.getByLabelText(BOX), 'What was new this week?{Enter}')
  expect(await screen.findByText('What was new for you in the last 7 days')).toBeInTheDocument()

  body = { ...digest, ranking: null }
  await user.type(screen.getByLabelText(BOX), 'And now?{Enter}')
  expect(await screen.findByText('You have not kept any papers in the last 7 days.')).toBeInTheDocument()
})

test('says what PaperScout can do when the request is something else', async () => {
  stubApi(() =>
    jsonResponse(200, {
      ...rankBody,
      plan: { ...rankBody.plan, intent: 'unsupported', papers: [] },
      results: [],
      ranking: null,
    }),
  )
  const user = userEvent.setup()
  render(<App />)

  await user.type(screen.getByLabelText(BOX), 'Write my thesis{Enter}')

  expect(await screen.findByText('PaperScout cannot do that')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByText('PaperScout cannot do that')).not.toBeInTheDocument()
})

test('a failed request shows the error and keeps the text', async () => {
  stubApi(() => jsonResponse(503, { error: 'The supervisor could not read the request: down', kind: 'model_unavailable' }))
  const user = userEvent.setup()
  render(<App />)

  await user.type(screen.getByLabelText(BOX), 'which first? 2611.00001 2611.00002{Enter}')

  expect(await screen.findByRole('alert')).toHaveTextContent('could not read the request')
  expect(screen.getByLabelText(BOX)).toHaveValue('which first? 2611.00001 2611.00002')
})
