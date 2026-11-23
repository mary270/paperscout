// Paste to verdict, in a real browser, against the real Django API. arXiv and the model
// are the fixed stand-ins in backend/papers/e2e.py (see playwright.config.js):
//   2611.00001  a glioma segmentation paper  -> keep 0.91
//   2611.00002  a lane detection paper       -> skip 0.04
//   2611.00003  a copy of 2611.00001         -> stopped by the library
//   anything else                            -> "arXiv has no paper with id ..."
import { expect, test } from '@playwright/test'

test('paste links, get verdicts, filter the reading list', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('API connected')).toBeVisible()
  await expect(page.getByText(/Paste an arXiv link above/)).toBeVisible()

  const box = page.getByLabel('arXiv links or a question')
  const judge = page.getByRole('button', { name: 'Judge paper' })
  const cards = page.getByRole('article')

  // A relevant paper is kept, with its reason and the model that judged it.
  await box.fill('https://arxiv.org/abs/2611.00001')
  await judge.click()
  await expect(cards).toHaveCount(1)
  const kept = cards.first()
  await expect(kept.getByText('Keep', { exact: true })).toBeVisible()
  await expect(kept.getByText('0.91')).toBeVisible()
  await expect(
    kept.getByRole('link', { name: 'Glioma Segmentation in Multi-Sequence MRI with a Small U-Net' }),
  ).toHaveAttribute('href', 'https://arxiv.org/abs/2611.00001v1')
  await expect(kept.getByText(/Brain tumor \(glioma\) segmentation/)).toBeVisible()
  await expect(kept.getByText(/Judged by e2e \(fake-model\)/)).toBeVisible()
  // The paper at a glance opens for the paper just judged (abstract only: no HTML here).
  await expect(kept.getByText('Paper at a glance')).toBeVisible()
  await expect(kept.getByText(/from the abstract only/)).toBeVisible()
  await expect(kept.getByText('Segmenting gliomas in multi-sequence MRI.')).toBeVisible()
  // The trace shows what the agent did: read, checked the library, gave its verdict.
  await kept.getByRole('button', { name: 'Show trace' }).click()
  await expect(kept.getByText(/Clear: it was sure/)).toBeVisible()
  const steps = kept.getByRole('list', { name: 'Agent steps' })
  await expect(steps.getByText(/Read the paper: Glioma Segmentation/)).toBeVisible()
  await expect(steps.getByText('Read your research topic.')).toBeVisible()
  await expect(steps.getByText(/Checked your library: it is empty/)).toBeVisible()
  await expect(steps.getByText('Verdict: keep 0.91')).toBeVisible()
  await expect(box).toHaveValue('')

  // An off-topic paper is skipped and goes to the top of the list.
  await box.fill('2611.00002')
  await judge.click()
  await expect(cards).toHaveCount(2)
  await expect(cards.first().getByText('Skip', { exact: true })).toBeVisible()
  await expect(cards.first()).toContainText('Lane Detection for Self-Driving Cars at Night')
  await expect(page.getByText('2 papers')).toBeVisible()

  // The same paper again, in another form, is not judged or added twice.
  await box.fill('arXiv:2611.00001v1')
  await judge.click()
  await expect(page.getByText(/Already in your reading list/)).toBeVisible()
  await expect(cards).toHaveCount(2)

  // A near-copy under another id is caught by the library and not judged again.
  await box.fill('2611.00003')
  await judge.click()
  await expect(page.getByText(/2611\.00003 looks like a copy of/)).toBeVisible()
  await expect(page.getByText(/similarity 1\.00/)).toBeVisible()
  await expect(cards).toHaveCount(2)

  // Words with no paper go to the supervisor, which says what PaperScout can do.
  await box.fill('glioma segmentation')
  await page.getByRole('button', { name: 'Ask PaperScout' }).click()
  await expect(page.getByText('PaperScout cannot do that')).toBeVisible()
  await page.getByRole('button', { name: 'Close' }).click()

  // A single link arXiv does not have: the error, with the text kept to fix.
  await box.fill('2611.99999')
  await judge.click()
  await expect(page.getByRole('alert')).toContainText('arXiv has no paper with id 2611.99999')
  await expect(box).toHaveValue('2611.99999')
  await expect(cards).toHaveCount(2)

  // The filters ask the API for keep or skip only.
  await page.getByRole('button', { name: 'Keep', exact: true }).click()
  await expect(cards).toHaveCount(1)
  await expect(cards.first()).toContainText('Glioma Segmentation')
  await page.getByRole('button', { name: 'Skip', exact: true }).click()
  await expect(cards).toHaveCount(1)
  await expect(cards.first()).toContainText('Lane Detection')
  await page.getByRole('button', { name: 'All', exact: true }).click()
  await expect(cards).toHaveCount(2)

  // Saved: a reload shows the same list, newest first.
  await page.reload()
  await expect(cards).toHaveCount(2)
  await expect(cards.first()).toContainText('Lane Detection')

  // Correct the skipped paper: it becomes a keep, shows the model's answer, and stays so.
  const lanes = cards.first()
  await lanes.getByRole('button', { name: 'Wrong? Mark as keep' }).click()
  await lanes.getByLabel(/Why should this be keep/).fill('Night-time imaging tricks I can reuse.')
  await lanes.getByRole('button', { name: 'Mark as keep', exact: true }).click()
  await expect(lanes.getByText('Corrected by you', { exact: true })).toBeVisible()
  await expect(lanes.getByText('Night-time imaging tricks I can reuse.')).toBeVisible()
  await expect(lanes.getByText(/The model said skip \(0\.04\)/)).toBeVisible()

  await page.getByRole('button', { name: 'Keep', exact: true }).click()
  await expect(cards).toHaveCount(2)
  await page.reload()
  await expect(cards.first().getByText('Corrected by you', { exact: true })).toBeVisible()
})

test('edit the research topic and keep it after a reload', async ({ page }) => {
  const topic = 'Meningioma detection in contrast-enhanced MRI, with explainable deep learning.'
  await page.goto('/')
  await expect(page.getByText(/The starting topic/)).toBeVisible()

  await page.getByRole('button', { name: 'Edit' }).click()
  // exact: the panel itself is labelled "Your research topic".
  await page.getByLabel('Research topic', { exact: true }).fill(topic)
  await page.getByRole('button', { name: 'Save topic' }).click()
  await expect(page.getByText('Topic saved')).toBeVisible()

  await page.reload()
  await expect(page.getByText(topic)).toBeVisible()
  await expect(page.getByText(/Papers already judged keep their verdict/)).toBeVisible()
})

test('ask which papers to read first, then what was new this week', async ({ page }) => {
  await page.goto('/')
  const box = page.getByLabel('arXiv links or a question')
  const cards = page.getByRole('article')

  // Two new papers and a question: the supervisor judges both, then ranks them.
  await box.fill('Which of these should I read first? 2611.00004 and 2611.00005')
  await expect(page.getByText(/2 papers found/)).toBeVisible()
  await page.getByRole('button', { name: 'Ask PaperScout' }).click()

  const order = page.getByRole('list', { name: 'Reading order' })
  await expect(order.getByRole('listitem')).toHaveCount(2)
  const first = order.getByRole('listitem').first()
  await expect(first).toContainText('Meningioma Detection')
  await expect(first.getByText('Read first')).toBeVisible()
  // The satellite paper is judged skip: ranked, but never marked "read first".
  const second = order.getByRole('listitem').nth(1)
  await expect(second).toContainText('Crop Field Segmentation')
  await expect(second.getByText('Read first')).toHaveCount(0)

  // Both were saved along the way and now appear in the reading list.
  await expect(cards.filter({ hasText: 'Meningioma Detection' })).toHaveCount(1)
  await expect(cards.filter({ hasText: 'Crop Field Segmentation' })).toHaveCount(1)

  // The weekly digest: the kept papers saved this week, ranked.
  await box.fill('What was new for me this week?')
  await box.press('Enter')
  await expect(page.getByText('What was new for you in the last 7 days')).toBeVisible()
  await expect(
    page
      .getByRole('list', { name: 'Reading order' })
      .getByRole('link', { name: /Meningioma Detection/ }),
  ).toBeVisible()
})
