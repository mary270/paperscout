// The supervisor's answer: the reading order (with the papers to read first marked), the
// weekly digest, or what PaperScout cannot do. Papers that could not be judged are listed.

const STATUS = {
  judged: 'judged now',
  already_saved: 'already in your list',
  duplicate: 'a copy of a saved paper',
  failed: 'could not be judged',
}

function Badge({ decision }) {
  const keep = decision === 'keep'
  return (
    <span
      className={`rounded-full px-2 py-0.5 text-xs font-semibold uppercase ${
        keep ? 'bg-good/10 text-good' : 'bg-ink/5 text-muted'
      }`}
    >
      {keep ? 'Keep' : 'Skip'}
    </span>
  )
}

function Ranking({ ranking }) {
  return (
    <>
      <ol className="mt-4 space-y-3" aria-label="Reading order">
        {ranking.order.map((item) => {
          const paper = item.paper
          const verdict = paper?.verdict
          return (
            <li
              key={item.rank}
              className={`rounded-2xl border p-4 ${
                item.read_first ? 'border-accent bg-accent-soft/30' : 'border-line'
              }`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-heading text-lg text-accent">{item.rank}.</span>
                {item.read_first && (
                  <span className="rounded-full bg-accent px-2 py-0.5 text-xs font-semibold text-white">
                    Read first
                  </span>
                )}
                {verdict && <Badge decision={verdict.decision} />}
                {verdict && <span className="text-sm text-muted">{verdict.score.toFixed(2)}</span>}
              </div>
              {paper ? (
                <a
                  href={paper.abs_url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 block font-semibold text-ink hover:text-accent hover:underline"
                >
                  {paper.title}
                </a>
              ) : (
                <p className="mt-1 text-muted">A paper that is no longer saved.</p>
              )}
              <p className="mt-1 text-sm">{item.why}</p>
              {paper?.crux?.problem?.text && (
                <p className="mt-1 text-xs text-muted">Problem: {paper.crux.problem.text}</p>
              )}
            </li>
          )
        })}
      </ol>
      <p className="mt-4 text-sm">{ranking.summary}</p>
      {!ranking.by_model && (
        <p className="mt-2 text-xs text-muted">
          Ordered by verdict and score, because the ranking step did not give a usable order.
        </p>
      )}
    </>
  )
}

export default function AskResult({ result, onClose }) {
  const { plan, results, ranking } = result
  const failed = results.filter((r) => r.status === 'failed')
  const heading = {
    rank: 'Reading order',
    digest: `What was new for you in the last ${plan.days} days`,
    judge: 'Judged',
    unsupported: 'PaperScout cannot do that',
  }[plan.intent]

  return (
    <section
      aria-labelledby="ask-result"
      className="mx-auto mt-8 w-full max-w-3xl rounded-3xl border border-line bg-paper p-5 text-left sm:p-6"
    >
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="ask-result" className="text-2xl">
          {heading}
        </h2>
        <button type="button" onClick={onClose} className="text-sm text-muted hover:text-ink">
          Close
        </button>
      </div>
      {plan.understood && <p className="mt-1 text-sm text-muted">{plan.understood}</p>}
      {plan.note && <p className="mt-1 text-sm text-accent">{plan.note}</p>}

      {plan.intent === 'unsupported' && (
        <p className="mt-3">
          PaperScout can judge papers, rank several by which to read first, or tell you what was
          new recently. Try: “Which 3 of these should I read first?” followed by arXiv links.
        </p>
      )}

      {ranking && <Ranking ranking={ranking} />}

      {plan.intent === 'digest' && !ranking && (
        <p className="mt-3 text-muted">
          You have not kept any papers in the last {plan.days} days.
        </p>
      )}

      {plan.intent !== 'digest' && results.length > 0 && (
        <details className="mt-4 text-sm" open={failed.length > 0}>
          <summary className="cursor-pointer text-muted">
            {results.length} paper{results.length > 1 ? 's' : ''}:{' '}
            {results.filter((r) => r.status === 'judged').length} judged now
            {failed.length > 0 && `, ${failed.length} could not be judged`}
          </summary>
          <ul className="mt-2 space-y-1" aria-label="Papers in the request">
            {results.map((r) => (
              <li key={r.pasted} className={r.status === 'failed' ? 'text-bad' : ''}>
                {r.paper?.title ?? r.pasted}: {STATUS[r.status]}
                {r.error && ` (${r.error})`}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
