// An arXiv id or link, as the backend accepts them (agent/arxiv_ids.py), roughly: enough
// to tell one pasted link from a request with several links or words.
const ARXIV = /(?:arxiv\.org\/(?:abs|pdf|html)\/)?(?:arxiv:)?(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?\/\d{7})(?:v\d+)?/gi

// The bare id, so a link and the same id count once: "https://arxiv.org/abs/2611.17712v2"
// and "2611.17712" are both "2611.17712".
function bareId(match) {
  return match
    .toLowerCase()
    .replace(/^arxiv\.org\/(?:abs|pdf|html)\//, '')
    .replace(/^arxiv:/, '')
    .replace(/v\d+$/, '')
}

export function countPapers(text) {
  return new Set((text.match(ARXIV) ?? []).map(bareId)).size
}

// One link and nothing else is judged directly, as before. Anything else (several links,
// or words) goes to the supervisor.
export function isSingleLink(text) {
  const value = text.trim()
  return !/\s/.test(value) && countPapers(value) === 1
}
