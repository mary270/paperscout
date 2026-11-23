import CorrectionForm from './CorrectionForm.jsx'
import PaperGlance from './PaperGlance.jsx'
import TraceView from './TraceView.jsx'

function authorLine(authors) {
  if (authors.length <= 3) return authors.join(', ')
  return `${authors.slice(0, 3).join(', ')} et al.`
}

function formatDate(iso) {
  if (!iso) return null
  return new Date(iso).toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  })
}

// "Judged by groq (openai/gpt-oss-120b), 4.2 s, 5 model calls, unclear: checked your
// corrections and saved papers". attempts counts model calls since the agent (W2-5).
function judgedBy(verdict) {
  const parts = [`Judged by ${verdict.provider} (${verdict.model})`]
  parts.push(`${(verdict.latency_ms / 1000).toFixed(1)} s`)
  if (verdict.attempts > 1) parts.push(`${verdict.attempts} model calls`)
  if (verdict.fallback_used) parts.push('after the main model failed twice')
  let text = parts.join(', ')
  if (verdict.path === 'unclear') text += '. Unclear at first, so it checked your corrections and saved papers'
  return text
}

function DecisionBadge({ decision }) {
  const keep = decision === 'keep'
  return (
    <span
      className={`rounded-full px-3 py-1 text-xs font-semibold tracking-wide uppercase ${
        keep ? 'bg-good/10 text-good' : 'bg-ink/5 text-muted'
      }`}
    >
      {keep ? 'Keep' : 'Skip'}
    </span>
  )
}

function ScoreMeter({ score }) {
  const percent = Math.round(score * 100)
  return (
    <span className="flex items-center gap-2 text-sm text-muted">
      <span
        aria-hidden="true"
        className="relative h-1.5 w-16 overflow-hidden rounded-full bg-line"
      >
        <span
          className="absolute inset-y-0 left-0 rounded-full bg-accent"
          style={{ width: `${percent}%` }}
        />
      </span>
      <span>
        <span className="sr-only">Relevance score </span>
        {score.toFixed(2)}
      </span>
    </span>
  )
}

export default function PaperCard({ paper, highlight = false, onCorrected = () => {} }) {
  const verdict = paper.verdict
  const corrected = verdict?.source === 'user'
  const modelVerdict = paper.model_verdict
  const published = formatDate(paper.published)
  return (
    <article
      id={`paper-${paper.id}`}
      className={`rounded-3xl border bg-paper p-5 text-left transition sm:p-6 ${
        highlight ? 'border-accent ring-2 ring-accent/20' : 'border-line'
      }`}
    >
      {verdict && (
        <div className="flex flex-wrap items-center gap-3">
          <DecisionBadge decision={verdict.decision} />
          {corrected ? (
            <span className="text-sm font-semibold text-accent">Corrected by you</span>
          ) : (
            <ScoreMeter score={verdict.score} />
          )}
        </div>
      )}
      <h3 className="mt-3 text-xl leading-snug">
        <a
          href={paper.abs_url}
          target="_blank"
          rel="noreferrer"
          className="text-ink hover:text-accent hover:underline"
        >
          {paper.title}
        </a>
      </h3>
      <p className="mt-1 text-sm text-muted">
        {authorLine(paper.authors)}
        {' · '}
        {paper.arxiv_id}
        {paper.primary_category && ` · ${paper.primary_category}`}
        {published && ` · ${published}`}
      </p>
      {verdict && <p className="mt-3 text-base">{verdict.reason}</p>}
      {corrected && modelVerdict && (
        <p className="mt-2 text-sm text-muted">
          The model said {modelVerdict.decision} ({modelVerdict.score.toFixed(2)}):{' '}
          {modelVerdict.reason}
        </p>
      )}
      <PaperGlance paper={paper} open={highlight} onUpdated={onCorrected} />
      {(modelVerdict ?? verdict)?.run_id && <TraceView paperId={paper.id} />}
      {verdict && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted">
            {corrected && modelVerdict
              ? `Judged by ${modelVerdict.provider} (${modelVerdict.model}), then corrected by you`
              : judgedBy(verdict)}
          </p>
          <CorrectionForm paper={paper} onCorrected={onCorrected} />
        </div>
      )}
    </article>
  )
}
