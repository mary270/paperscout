import { useEffect, useId, useState } from 'react'

import { getTopic, saveTopic } from '../api.js'

const MIN_LENGTH = 20
const MAX_LENGTH = 1000

export default function TopicPanel() {
  const [topic, setTopic] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [draft, setDraft] = useState(null) // null while not editing
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const [saved, setSaved] = useState(false)
  const fieldId = useId()

  useEffect(() => {
    let active = true
    getTopic()
      .then((body) => active && setTopic(body))
      .catch((failure) => active && setLoadError(failure.message))
    return () => {
      active = false
    }
  }, [])

  function startEditing() {
    setDraft(topic.text)
    setError(null)
    setSaved(false)
  }

  async function save(event) {
    event.preventDefault()
    const text = draft.trim()
    if (text.length < MIN_LENGTH) {
      setError(`Describe your topic in at least ${MIN_LENGTH} characters.`)
      return
    }
    setSaving(true)
    setError(null)
    try {
      setTopic(await saveTopic(text))
      setDraft(null)
      setSaved(true)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSaving(false)
    }
  }

  if (loadError) return null // the API status in the header already explains the problem
  if (topic === null) {
    return <p className="mx-auto max-w-2xl text-center text-sm text-muted">Loading your topic…</p>
  }

  return (
    <section
      aria-labelledby={`${fieldId}-heading`}
      className="mx-auto max-w-2xl rounded-3xl border border-line bg-accent-soft/40 px-5 py-4 text-left"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 id={`${fieldId}-heading`} className="text-sm font-semibold tracking-wide text-accent uppercase">
          Your research topic
        </h2>
        {draft === null && (
          <button
            type="button"
            onClick={startEditing}
            className="rounded-full px-3 py-1 text-sm text-accent hover:bg-accent-soft"
          >
            Edit
          </button>
        )}
      </div>

      {draft === null ? (
        <>
          <p className="mt-2 text-base">{topic.text}</p>
          <p className="mt-2 text-xs text-muted">
            {topic.is_default
              ? 'The starting topic. Edit it to describe your own research.'
              : 'New papers are judged against this. Papers already judged keep their verdict.'}
          </p>
          {saved && (
            <p role="status" className="mt-2 text-sm text-good">
              Topic saved. The next paper will be judged against it.
            </p>
          )}
        </>
      ) : (
        <form onSubmit={save} noValidate className="mt-2">
          <label htmlFor={fieldId} className="sr-only">
            Research topic
          </label>
          <textarea
            id={fieldId}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={4}
            maxLength={MAX_LENGTH}
            disabled={saving}
            aria-invalid={error ? 'true' : undefined}
            aria-describedby={`${fieldId}-help`}
            className="w-full rounded-2xl border border-line bg-paper px-4 py-3 text-base focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
          />
          <p id={`${fieldId}-help`} className="mt-1 text-xs text-muted">
            What you work on, and what would be useful to you. {draft.trim().length} / {MAX_LENGTH}{' '}
            characters.
          </p>
          {error && (
            <p role="alert" className="mt-2 text-sm text-bad">
              {error}
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <button
              type="submit"
              disabled={saving}
              className="rounded-full bg-accent px-5 py-2 text-sm font-semibold text-white hover:bg-accent/90 disabled:opacity-70"
            >
              {saving ? 'Saving…' : 'Save topic'}
            </button>
            <button
              type="button"
              onClick={() => setDraft(null)}
              disabled={saving}
              className="rounded-full px-5 py-2 text-sm text-muted hover:text-ink"
            >
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  )
}
