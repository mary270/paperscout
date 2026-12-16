"""/label/: a small page for labelling the eval candidates, for local development only.

It is a plain Django page (not part of the React app): one paper at a time, its title and
abstract, Yes / No / Skip, an optional note, and Undo. Each answer is written straight
into eval/candidates.csv. It refuses to run unless DJANGO_DEBUG=true.
"""

import json
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from evals.labelling import LabelError, progress, queue, save_label
from evals.split import read_labelled

CANDIDATES = Path(settings.BASE_DIR).parent / 'eval' / 'candidates.csv'


def candidates_path():
    return getattr(settings, 'EVAL_CANDIDATES', CANDIDATES)


def only_in_debug():
    if not settings.DEBUG:
        raise Http404('Labelling is only available in local development.')


def state(rows, last=None, skipped=()):
    waiting = [row for row in queue(rows) if row['arxiv_id'] not in skipped]
    paper = waiting[0] if waiting else None
    return {
        'progress': progress(rows),
        'paper': {
            'arxiv_id': paper['arxiv_id'],
            'title': paper['title'],
            'abstract': paper['abstract'],
            'group': paper['group'],
            'published': paper['published'],
            'url': paper['url'],
        }
        if paper
        else None,
        'last': last,
    }


@csrf_exempt  # local development only; the page and the API are the same origin
@require_http_methods(['GET', 'POST'])
def label_api(request):
    only_in_debug()
    path = candidates_path()
    if not path.exists():
        return JsonResponse(
            {'error': f'{path} not found. Run: manage.py eval_candidates'}, status=404
        )
    skipped = set(filter(None, request.GET.get('skip', '').split(',')))
    if request.method == 'GET':
        return JsonResponse(state(read_labelled(path), skipped=skipped))
    try:
        body = json.loads(request.body or b'{}')
        rows = save_label(path, body.get('arxiv_id', ''), body.get('label', ''), body.get('note'))
    except (ValueError, LabelError) as error:
        return JsonResponse({'error': str(error)}, status=400)
    last = {'arxiv_id': body['arxiv_id'], 'label': body.get('label', '')}
    return JsonResponse(state(rows, last, skipped=skipped))


def label_page(request):
    only_in_debug()
    return HttpResponse(PAGE)


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PaperScout: label the eval papers</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Epilogue:wght@500&family=Pontano+Sans&display=swap">
<style>
  :root { --ink:#2f2e30; --muted:#6b6a6e; --line:#e7e5ea; --accent:#7237eb; --soft:#f1ebfd;
          --good:#1f7a4d; --bad:#b42318; }
  body { margin:0; background:#fff; color:var(--ink); font:18px/1.5 'Pontano Sans', system-ui, sans-serif; }
  main { max-width:760px; margin:0 auto; padding:32px 16px 64px; }
  h1 { font:500 28px/1.2 Epilogue, system-ui, sans-serif; letter-spacing:-.02em; margin:0 0 4px; }
  .muted { color:var(--muted); font-size:15px; }
  .bar { height:8px; background:var(--line); border-radius:99px; overflow:hidden; margin:16px 0 4px; }
  .bar > span { display:block; height:100%; background:var(--accent); }
  .card { border:1px solid var(--line); border-radius:24px; padding:24px; margin-top:24px; }
  .card h2 { font:500 22px/1.3 Epilogue, system-ui, sans-serif; margin:8px 0; }
  .card a { color:var(--ink); }
  .tag { font-size:12px; background:#f4f4f5; border-radius:99px; padding:2px 10px; color:var(--muted); }
  textarea { width:100%; box-sizing:border-box; border:1px solid var(--line); border-radius:16px;
             padding:10px 14px; font:inherit; font-size:15px; margin-top:16px; }
  .buttons { display:flex; gap:12px; flex-wrap:wrap; margin-top:16px; }
  button { font:inherit; border-radius:99px; padding:10px 22px; cursor:pointer; border:1px solid var(--line); background:#fff; }
  .yes { background:var(--good); color:#fff; border-color:var(--good); font-weight:600; }
  .no { background:var(--bad); color:#fff; border-color:var(--bad); font-weight:600; }
  .error { color:var(--bad); }
  kbd { font-size:12px; border:1px solid var(--line); border-radius:6px; padding:0 5px; }
</style>
</head>
<body>
<main>
  <h1>Label the eval papers</h1>
  <p class="muted">Would you want to read this paper for your research? Decide from the title and
  abstract, before PaperScout judges it. Aim for at least 10 yes and 10 no.</p>
  <div class="bar"><span id="fill" style="width:0"></span></div>
  <p class="muted" id="counts">Loading…</p>
  <p class="error" id="error" role="alert"></p>
  <div id="paper"></div>
</main>
<script>
const api = '/label/api/'
let current = null
let last = null
const skipped = new Set()  // skipped papers stay unlabelled; not offered again this session

function esc(s) { return String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])) }

function show(data) {
  const p = data.progress
  const done = p.yes + p.no
  document.getElementById('fill').style.width = (100 * done / Math.max(20, done)) + '%'
  document.getElementById('counts').textContent =
    `${p.yes} yes · ${p.no} no · ${p.left} not labelled yet (of ${p.total})` +
    (p.yes >= 10 && p.no >= 10 ? ' · enough for the small eval ✓' : '')
  last = data.last && data.last.label ? data.last : last
  current = data.paper
  const box = document.getElementById('paper')
  if (!current) { box.innerHTML = '<p>Every paper is labelled.</p>'; return }
  box.innerHTML = `
    <article class="card">
      <span class="tag">found by the "${esc(current.group)}" search · ${esc(current.published)}</span>
      <h2><a href="${esc(current.url)}" target="_blank" rel="noreferrer">${esc(current.title)}</a></h2>
      <p>${esc(current.abstract)}</p>
      <label class="muted" for="note">Note (optional, for hard calls)</label>
      <textarea id="note" rows="2" placeholder="e.g. brain MRI, but stroke, not tumours"></textarea>
      <div class="buttons">
        <button class="yes" onclick="answer('yes')">Yes, relevant <kbd>Y</kbd></button>
        <button class="no" onclick="answer('no')">No <kbd>N</kbd></button>
        <button onclick="skip()">Skip for now <kbd>S</kbd></button>
        ${last ? `<button onclick="undo()">Undo last (${esc(last.arxiv_id)})</button>` : ''}
      </div>
    </article>`
}

async function call(method, body) {
  const query = skipped.size ? '?skip=' + encodeURIComponent([...skipped].join(',')) : ''
  const response = await fetch(api + query, { method, headers: { 'Content-Type': 'application/json' },
                                      body: body ? JSON.stringify(body) : undefined })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || 'Saving failed.')
  return data
}

async function answer(label) {
  try {
    document.getElementById('error').textContent = ''
    const note = document.getElementById('note').value
    show(await call('POST', { arxiv_id: current.arxiv_id, label, note }))
  } catch (e) { document.getElementById('error').textContent = e.message }
}

function skip() {
  skipped.add(current.arxiv_id)
  load()
}

async function undo() {
  try {
    const data = await call('POST', { arxiv_id: last.arxiv_id, label: '', note: null })
    last = null
    show(data)
  } catch (e) { document.getElementById('error').textContent = e.message }
}

async function load() {
  try {
    let data = await call('GET')
    show(data)
  } catch (e) { document.getElementById('error').textContent = e.message }
}

document.addEventListener('keydown', (event) => {
  if (event.target.tagName === 'TEXTAREA' || !current) return
  if (event.key === 'y') answer('yes')
  if (event.key === 'n') answer('no')
  if (event.key === 's') skip()
})
load()
</script>
</body>
</html>
"""
