import { useId, useState } from 'react'

import { correctPaper } from '../api.js'

const NOTE_MAX = 500

// "Wrong? Mark as keep/skip", then an optional note saying why. The note is shown to the
// judge later, next to similar papers, so a reason helps more than a bare decision.
export default function CorrectionForm({ paper, onCorrected }) {
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)
  const fieldId = useId()

  const current = paper.verdict?.decision
  if (!current) return null
  const target = current === 'keep' ? 'skip' : 'keep'

  async function save(event) {
    event.preventDefault()
    setSaving(true)
    setError(null)
    try {
      const updated = await correctPaper(paper.id, target, note.trim())
      setOpen(false)
      setNote('')
      onCorrected(updated)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSaving(false)
    }
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded-full border border-line px-3 py-1 text-sm text-muted hover:border-accent hover:text-accent"
      >
        Wrong? Mark as {target}
      </button>
    )
  }

  return (
    <form onSubmit={save} noValidate className="mt-1 w-full rounded-2xl bg-ink/[0.03] p-4">
      <label htmlFor={fieldId} className="text-sm font-semibold">
        Why should this be {target}? <span className="font-normal text-muted">(optional)</span>
      </label>
      <textarea
        id={fieldId}
        value={note}
        onChange={(event) => setNote(event.target.value)}
        rows={2}
        maxLength={NOTE_MAX}
        disabled={saving}
        placeholder={
          target === 'keep'
            ? 'e.g. classification, not segmentation, but the dataset is useful to me'
            : 'e.g. brain MRI, but stroke lesions, not tumours'
        }
        className="mt-2 w-full rounded-xl border border-line bg-paper px-3 py-2 text-sm focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none"
      />
      {error && (
        <p role="alert" className="mt-2 text-sm text-bad">
          {error}
        </p>
      )}
      <div className="mt-2 flex gap-2">
        <button
          type="submit"
          disabled={saving}
          className="rounded-full bg-accent px-4 py-1.5 text-sm font-semibold text-white hover:bg-accent/90 disabled:opacity-70"
        >
          {saving ? 'Saving…' : `Mark as ${target}`}
        </button>
        <button
          type="button"
          onClick={() => {
            setOpen(false)
            setError(null)
          }}
          disabled={saving}
          className="rounded-full px-4 py-1.5 text-sm text-muted hover:text-ink"
        >
          Cancel
        </button>
      </div>
    </form>
  )
}
