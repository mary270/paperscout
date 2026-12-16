import { useCallback, useEffect, useState } from 'react'

import { listPapers } from './api.js'
import ApiStatus from './components/ApiStatus.jsx'
import AskResult from './components/AskResult.jsx'
import PasteBox from './components/PasteBox.jsx'
import ReadingList from './components/ReadingList.jsx'
import TopicPanel from './components/TopicPanel.jsx'
import { CODE_URL, DEMO, DEMO_NOTE } from './demo.js'

function matchesFilter(paper, filter) {
  return filter === 'all' || paper.verdict?.decision === filter
}

export default function App() {
  const [filter, setFilter] = useState('all')
  const [list, setList] = useState({ papers: [], count: 0, next: null })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const [askResult, setAskResult] = useState(null)
  // Bumped after a request that may have judged new papers, so the list is read again.
  const [listVersion, setListVersion] = useState(0)
  const [highlightId, setHighlightId] = useState(null)

  // The first page for the current filter. `loading` is set by whatever changed the filter,
  // so this effect only fetches, and it ignores a reply that arrives after the filter
  // changed again.
  useEffect(() => {
    let current = true
    listPapers({ decision: filter })
      .then((page) => {
        if (!current) return
        setList({ papers: page.results, count: page.count, next: page.next })
        setError(null)
      })
      .catch((failure) => current && setError(failure.message))
      .finally(() => current && setLoading(false))
    return () => {
      current = false
    }
  }, [filter, listVersion])

  function handleAsked(result) {
    setNotice(null)
    setHighlightId(null)
    setAskResult(result)
    if (result.results.some((r) => r.status === 'judged')) setListVersion((v) => v + 1)
  }

  function changeFilter(value) {
    if (value === filter) return
    setLoading(true)
    setError(null)
    setFilter(value)
  }

  const loadMore = useCallback(async () => {
    setLoading(true)
    try {
      const page = await listPapers({ url: list.next })
      setList((current) => ({
        papers: [...current.papers, ...page.results],
        count: page.count,
        next: page.next,
      }))
    } catch (failure) {
      setError(failure.message)
    } finally {
      setLoading(false)
    }
  }, [list.next])

  function handleJudged(paper) {
    setHighlightId(paper.id)
    if (paper.duplicate) {
      const { pasted_arxiv_id: pasted, similarity } = paper.duplicate
      setNotice(
        `${pasted} looks like a copy of “${paper.title}” in your reading list ` +
          `(similarity ${similarity.toFixed(2)}), so it was not judged again.`,
      )
    } else if (paper.already_saved) {
      setNotice(`Already in your reading list: “${paper.title}”.`)
    } else {
      setNotice(null)
    }
    setList((current) => {
      const others = current.papers.filter((p) => p.id !== paper.id)
      if (!matchesFilter(paper, filter)) return current
      const isNew = others.length === current.papers.length
      return {
        ...current,
        papers: [paper, ...others],
        count: isNew ? current.count + 1 : current.count,
      }
    })
  }

  // A corrected paper may no longer match the filter (a keep corrected to skip, while
  // showing keeps only); then it leaves the list.
  function handleCorrected(paper) {
    setHighlightId(paper.id)
    setNotice(null)
    setList((current) => {
      if (matchesFilter(paper, filter)) {
        return { ...current, papers: current.papers.map((p) => (p.id === paper.id ? paper : p)) }
      }
      return {
        ...current,
        papers: current.papers.filter((p) => p.id !== paper.id),
        count: current.count - 1,
      }
    })
  }

  return (
    <div className="min-h-screen">
      <header className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-6 sm:px-8">
        <a href="/" className="flex items-center gap-2 text-ink no-underline">
          <span
            aria-hidden="true"
            className="grid size-9 place-items-center rounded-lg bg-accent font-heading text-sm font-semibold text-white"
          >
            PS
          </span>
          <span className="font-heading text-xl font-medium tracking-tight">PaperScout</span>
        </a>
        <ApiStatus />
      </header>

      <main className="mx-auto max-w-5xl px-4 pt-8 pb-24 sm:px-8 sm:pt-14">
        <div className="text-center">
          <h1 className="text-4xl leading-tight sm:text-5xl">
            Keep or skip new arXiv papers, with a reason
          </h1>
          <p className="mx-auto mt-5 max-w-xl text-lg text-muted">
            Paste a link and PaperScout judges the paper against your research topic.
          </p>
          {DEMO && (
            <p className="mx-auto mt-4 max-w-2xl rounded-lg bg-accent-soft px-4 py-3 text-sm text-ink">
              {DEMO_NOTE}{' '}
              <a href={CODE_URL} className="font-medium text-accent">
                See the code
              </a>
            </p>
          )}
        </div>

        <div className="mt-8">
          <TopicPanel />
        </div>

        <div className="mt-8">
          <PasteBox onJudged={handleJudged} onAsked={handleAsked} />
          {notice && (
            <p role="status" className="mx-auto mt-3 max-w-2xl text-center text-sm text-accent">
              {notice}
            </p>
          )}
        </div>

        {askResult && <AskResult result={askResult} onClose={() => setAskResult(null)} />}

        <ReadingList
          papers={list.papers}
          count={list.count}
          filter={filter}
          onFilter={changeFilter}
          hasMore={Boolean(list.next)}
          onLoadMore={loadMore}
          loading={loading}
          error={error}
          highlightId={highlightId}
          onCorrected={handleCorrected}
        />
      </main>
    </div>
  )
}
