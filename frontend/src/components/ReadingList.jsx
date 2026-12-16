import PaperCard from './PaperCard.jsx'

const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'keep', label: 'Keep' },
  { value: 'skip', label: 'Skip' },
]

const EMPTY = {
  all: 'No papers yet. Paste an arXiv link above to judge your first one.',
  keep: 'No papers kept yet.',
  skip: 'No papers skipped yet.',
}

export default function ReadingList({
  papers,
  count,
  filter,
  onFilter,
  hasMore,
  onLoadMore,
  loading,
  error,
  highlightId,
  onCorrected,
}) {
  return (
    <section aria-labelledby="reading-list" className="mx-auto mt-16 w-full max-w-3xl">
      <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-line pb-3">
        <h2 id="reading-list" className="text-2xl">
          Reading list
        </h2>
        <div role="group" aria-label="Show" className="flex gap-1 rounded-full bg-ink/5 p-1">
          {FILTERS.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={filter === value}
              onClick={() => onFilter(value)}
              className={`rounded-full px-4 py-1.5 text-sm transition ${
                filter === value ? 'bg-paper text-ink shadow-sm' : 'text-muted hover:text-ink'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <p role="alert" className="mt-6 text-bad">
          {error}
        </p>
      )}

      {!error && !loading && papers.length === 0 && (
        <p className="mt-10 text-center text-muted">{EMPTY[filter]}</p>
      )}

      {papers.length > 0 && (
        <>
          <p className="mt-4 text-sm text-muted">
            {count} {count === 1 ? 'paper' : 'papers'}
          </p>
          <ul className="mt-3 flex flex-col gap-4">
            {papers.map((paper) => (
              <li key={paper.id}>
                <PaperCard
                  paper={paper}
                  highlight={paper.id === highlightId}
                  onCorrected={onCorrected}
                />
              </li>
            ))}
          </ul>
        </>
      )}

      {loading && <p className="mt-6 text-center text-sm text-muted">Loading papers…</p>}

      {hasMore && !loading && (
        <div className="mt-6 text-center">
          <button
            type="button"
            onClick={onLoadMore}
            className="rounded-full border border-line px-5 py-2 text-sm text-ink hover:border-accent hover:text-accent"
          >
            Load more
          </button>
        </div>
      )}
    </section>
  )
}
