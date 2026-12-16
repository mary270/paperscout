import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'

import PaperCard from './PaperCard.jsx'

const modelVerdict = {
  id: 1,
  source: 'model',
  decision: 'keep',
  score: 0.81,
  reason: 'Brain MRI segmentation, close to the topic.',
  provider: 'groq',
  model: 'openai/gpt-oss-120b',
  attempts: 1,
  latency_ms: 1800,
}

const paper = {
  id: 7,
  arxiv_id: '2611.00003',
  title: 'Stroke Lesion Segmentation in Diffusion MRI',
  authors: ['Ada Example'],
  primary_category: 'eess.IV',
  published: '2026-11-04T12:00:00Z',
  abs_url: 'https://arxiv.org/abs/2611.00003v1',
  verdict: modelVerdict,
  model_verdict: null,
}

const corrected = {
  ...paper,
  verdict: {
    ...modelVerdict,
    id: 2,
    source: 'user',
    decision: 'skip',
    score: 0,
    reason: 'Brain MRI, but stroke, not tumours.',
    provider: 'you',
    model: 'correction',
  },
  model_verdict: modelVerdict,
}

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

test('offers the opposite decision', () => {
  render(<PaperCard paper={paper} />)

  expect(screen.getByRole('button', { name: 'Wrong? Mark as skip' })).toBeInTheDocument()
  expect(screen.getByText(/Judged by groq/)).toBeInTheDocument()
})

test('marks a paper as wrong with a note', async () => {
  const fetchMock = vi.fn(async () => jsonResponse(201, corrected))
  vi.stubGlobal('fetch', fetchMock)
  const onCorrected = vi.fn()
  const user = userEvent.setup()
  render(<PaperCard paper={paper} onCorrected={onCorrected} />)

  await user.click(screen.getByRole('button', { name: 'Wrong? Mark as skip' }))
  await user.type(
    screen.getByLabelText(/Why should this be skip/),
    'Brain MRI, but stroke, not tumours.',
  )
  await user.click(screen.getByRole('button', { name: 'Mark as skip' }))

  await vi.waitFor(() => expect(onCorrected).toHaveBeenCalledWith(corrected))
  const [url, options] = fetchMock.mock.calls[0]
  expect(url).toBe('/api/v1/papers/7/correct/')
  expect(JSON.parse(options.body)).toEqual({
    decision: 'skip',
    note: 'Brain MRI, but stroke, not tumours.',
  })
})

test('a note is optional', async () => {
  const fetchMock = vi.fn(async () => jsonResponse(201, corrected))
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<PaperCard paper={paper} onCorrected={() => {}} />)

  await user.click(screen.getByRole('button', { name: 'Wrong? Mark as skip' }))
  await user.click(screen.getByRole('button', { name: 'Mark as skip' }))

  await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled())
  expect(JSON.parse(fetchMock.mock.calls[0][1].body).note).toBe('')
})

test('shows the API error and keeps the form open', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => jsonResponse(400, { error: 'The paper is already marked skip.' })),
  )
  const user = userEvent.setup()
  render(<PaperCard paper={paper} onCorrected={() => {}} />)

  await user.click(screen.getByRole('button', { name: 'Wrong? Mark as skip' }))
  await user.click(screen.getByRole('button', { name: 'Mark as skip' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('already marked skip')
  expect(screen.getByLabelText(/Why should this be skip/)).toBeInTheDocument()
})

test('cancel closes the form without calling the API', async () => {
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  const user = userEvent.setup()
  render(<PaperCard paper={paper} />)

  await user.click(screen.getByRole('button', { name: 'Wrong? Mark as skip' }))
  await user.click(screen.getByRole('button', { name: 'Cancel' }))

  expect(screen.getByRole('button', { name: 'Wrong? Mark as skip' })).toBeInTheDocument()
  expect(fetchMock).not.toHaveBeenCalled()
})

test('a corrected paper shows both decisions', () => {
  render(<PaperCard paper={corrected} />)

  expect(screen.getByText('Skip')).toBeInTheDocument()
  expect(screen.getByText('Corrected by you')).toBeInTheDocument()
  expect(screen.getByText('Brain MRI, but stroke, not tumours.')).toBeInTheDocument()
  expect(
    screen.getByText('The model said keep (0.81): Brain MRI segmentation, close to the topic.'),
  ).toBeInTheDocument()
  expect(screen.getByText(/Judged by groq \(openai\/gpt-oss-120b\), then corrected by you/))
    .toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Wrong? Mark as keep' })).toBeInTheDocument()
})

test('says when the agent took the unclear path or used the fallback model', () => {
  render(
    <PaperCard
      paper={{
        ...paper,
        verdict: { ...modelVerdict, attempts: 7, path: 'unclear', fallback_used: true, latency_ms: 4200 },
      }}
    />,
  )

  expect(
    screen.getByText(
      'Judged by groq (openai/gpt-oss-120b), 4.2 s, 7 model calls, after the main model failed twice. ' +
        'Unclear at first, so it checked your corrections and saved papers',
    ),
  ).toBeInTheDocument()
})

test('shows the paper at a glance with where each point came from', () => {
  const crux = {
    problem: { text: 'Predicting IDH status in gliomas.', source: 'abstract' },
    research_gap: { text: 'Earlier work ignores tumour regions.', source: 'research_gap' },
    approach: { text: 'A tumour-aware U-Net.', source: 'abstract' },
    results: { text: 'Beats an MRI-only baseline.', source: 'abstract' },
    limitations: { text: 'One dataset only.', source: 'limitations' },
    future_work: { text: '', source: 'not_stated' },
  }
  render(<PaperCard paper={{ ...paper, crux, crux_basis: 'full_text' }} highlight />)

  expect(screen.getByText('Paper at a glance')).toBeInTheDocument()
  expect(screen.getByText(/from the introduction, conclusion and abstract/)).toBeInTheDocument()
  expect(screen.getByText('Earlier work ignores tumour regions.')).toBeInTheDocument()
  expect(screen.getByText('Not stated in the paper.')).toBeInTheDocument()
  expect(screen.getAllByText('introduction')).toHaveLength(1)
})

test('offers to make the glance when a paper has none', async () => {
  const withCrux = {
    ...paper,
    crux: {
      problem: { text: 'P.', source: 'abstract' },
      research_gap: { text: '', source: 'not_stated' },
      approach: { text: 'A.', source: 'abstract' },
      results: { text: 'R.', source: 'abstract' },
      limitations: { text: '', source: 'not_stated' },
      future_work: { text: '', source: 'not_stated' },
    },
    crux_basis: 'abstract_only',
  }
  vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(200, withCrux)))
  const onUpdated = vi.fn()
  const user = userEvent.setup()
  render(<PaperCard paper={{ ...paper, crux: null }} onCorrected={onUpdated} />)

  await user.click(screen.getByRole('button', { name: 'Show the paper at a glance' }))

  await vi.waitFor(() => expect(onUpdated).toHaveBeenCalledWith(withCrux))
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/papers/7/crux/')
})
