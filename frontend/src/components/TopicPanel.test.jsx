import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { vi } from 'vitest'

import TopicPanel from './TopicPanel.jsx'

const STARTING = 'Brain tumor detection and segmentation in MRI with deep learning.'
const NEW = 'Meningioma detection in contrast-enhanced MRI, with explainable deep learning.'

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function stubTopicApi({ get, put }) {
  const calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url, options = {}) => {
      calls.push({ method: options.method ?? 'GET', body: options.body && JSON.parse(options.body) })
      return (options.method === 'PUT' ? put : get)()
    }),
  )
  return calls
}

const starting = () => jsonResponse(200, { text: STARTING, updated_at: null, is_default: true })

test('shows the current topic and says when it is the starting one', async () => {
  stubTopicApi({ get: starting })

  render(<TopicPanel />)

  expect(await screen.findByText(STARTING)).toBeInTheDocument()
  expect(screen.getByText(/The starting topic/)).toBeInTheDocument()
})

test('edits and saves the topic', async () => {
  const calls = stubTopicApi({
    get: starting,
    put: () => jsonResponse(200, { text: NEW, updated_at: '2026-11-21T09:00:00Z', is_default: false }),
  })
  const user = userEvent.setup()
  render(<TopicPanel />)
  await user.click(await screen.findByRole('button', { name: 'Edit' }))

  const field = screen.getByLabelText('Research topic')
  expect(field).toHaveValue(STARTING)
  await user.clear(field)
  await user.type(field, NEW)
  await user.click(screen.getByRole('button', { name: 'Save topic' }))

  expect(await screen.findByText(NEW)).toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent('Topic saved')
  expect(screen.getByText(/Papers already judged keep their verdict/)).toBeInTheDocument()
  expect(calls.find((c) => c.method === 'PUT').body).toEqual({ text: NEW })
})

test('refuses a topic that is too short without calling the API', async () => {
  const calls = stubTopicApi({ get: starting })
  const user = userEvent.setup()
  render(<TopicPanel />)
  await user.click(await screen.findByRole('button', { name: 'Edit' }))

  await user.clear(screen.getByLabelText('Research topic'))
  await user.type(screen.getByLabelText('Research topic'), 'glioma')
  await user.click(screen.getByRole('button', { name: 'Save topic' }))

  expect(screen.getByRole('alert')).toHaveTextContent('at least 20 characters')
  expect(calls.some((c) => c.method === 'PUT')).toBe(false)
})

test('shows the API error and keeps the draft', async () => {
  stubTopicApi({
    get: starting,
    put: () => jsonResponse(400, { error: 'Keep the topic under 1000 characters.', kind: 'invalid_topic' }),
  })
  const user = userEvent.setup()
  render(<TopicPanel />)
  await user.click(await screen.findByRole('button', { name: 'Edit' }))

  await user.type(screen.getByLabelText('Research topic'), ' and more')
  await user.click(screen.getByRole('button', { name: 'Save topic' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('under 1000 characters')
  expect(screen.getByLabelText('Research topic')).toHaveValue(`${STARTING} and more`)
})

test('cancel leaves the topic as it was', async () => {
  stubTopicApi({ get: starting })
  const user = userEvent.setup()
  render(<TopicPanel />)
  await user.click(await screen.findByRole('button', { name: 'Edit' }))

  await user.type(screen.getByLabelText('Research topic'), ' changed')
  await user.click(screen.getByRole('button', { name: 'Cancel' }))

  expect(screen.getByText(STARTING)).toBeInTheDocument()
  expect(screen.queryByLabelText('Research topic')).not.toBeInTheDocument()
})

test('shows nothing when the API cannot be reached (the header explains it)', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => {
      throw new TypeError('Failed to fetch')
    }),
  )

  const { container } = render(<TopicPanel />)

  await vi.waitFor(() => expect(container).toBeEmptyDOMElement())
})
