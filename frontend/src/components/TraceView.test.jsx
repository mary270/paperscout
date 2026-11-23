import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'

import TraceView from './TraceView.jsx'

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const run = {
  run_id: 'abc123',
  outcome: 'verdict',
  path: 'unclear',
  error: '',
  input_tokens: 9000,
  output_tokens: 1195,
  latency_ms: 11000,
  rate_limit_wait_ms: 9000,
  model_calls: 6,
  tool_calls: 7,
  steps: [
    { position: 1, kind: 'model', name: 'groq (m)', status: 'model', summary: 'groq (m) chose its next step in 1.0 s' },
    { position: 2, kind: 'tool', name: 'fetch_arxiv', status: 'ok', summary: 'Read the paper: Glioma MRI' },
    { position: 3, kind: 'tool', name: 'give_verdict', status: 'blocked', summary: 'a score of 0.58 is unclear.' },
    { position: 4, kind: 'tool', name: 'give_verdict', status: 'accepted', summary: 'Verdict: keep 0.65' },
  ],
}

test('opens the trace with the path, totals and each step', async () => {
  const fetchMock = vi.fn(async () => jsonResponse(200, run))
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<TraceView paperId={7} />)

  await user.click(screen.getByRole('button', { name: 'Show trace' }))

  expect(await screen.findByText(/Unclear: it was unsure/)).toBeInTheDocument()
  expect(
    screen.getByText(
      '6 model calls · 7 tool calls · 10,195 tokens · 11.0 s · 9.0 s of it waiting for the rate limit',
    ),
  ).toBeInTheDocument()
  const steps = within(screen.getByRole('list', { name: 'Agent steps' })).getAllByRole('listitem')
  expect(steps).toHaveLength(4)
  expect(steps[2]).toHaveAttribute('data-status', 'blocked')
  expect(steps[2]).toHaveTextContent('give_verdicta score of 0.58 is unclear.')
  expect(steps[3]).toHaveTextContent('Verdict: keep 0.65')
  expect(fetchMock).toHaveBeenCalledWith('/api/v1/papers/7/trace/', undefined)
})

test('loads once, then hides and shows again without asking the API', async () => {
  const fetchMock = vi.fn(async () => jsonResponse(200, run))
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<TraceView paperId={7} />)

  await user.click(screen.getByRole('button', { name: 'Show trace' }))
  await screen.findByText(/Unclear/)
  await user.click(screen.getByRole('button', { name: 'Hide trace' }))
  await user.click(screen.getByRole('button', { name: 'Show trace' }))

  expect(screen.getByText(/Unclear/)).toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

test('says when a paper was judged before traces were kept', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      jsonResponse(404, { error: 'This paper was judged before PaperScout kept traces.', kind: 'no_trace' }),
    ),
  )
  const user = userEvent.setup()
  render(<TraceView paperId={7} />)

  await user.click(screen.getByRole('button', { name: 'Show trace' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('before PaperScout kept traces')
})
