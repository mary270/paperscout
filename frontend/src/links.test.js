import { countPapers, isSingleLink } from './links.js'

test('counts each paper once, in any form', () => {
  expect(
    countPapers(
      'Which first? https://arxiv.org/abs/2611.17712, 2611.24440v2 arXiv:2611.13912 2611.17712v1',
    ),
  ).toBe(3)
  expect(countPapers('In 2026 I read version 1.5 of BraTS')).toBe(0)
  expect(countPapers('cs/0112017 and hep-th/9901001')).toBe(2)
})

test('one link alone is judged directly; anything else is a request', () => {
  expect(isSingleLink('  https://arxiv.org/abs/2611.17712 ')).toBe(true)
  expect(isSingleLink('2611.17712v2')).toBe(true)
  expect(isSingleLink('is 2611.17712 useful?')).toBe(false)
  expect(isSingleLink('2611.17712 2611.24440')).toBe(false)
  expect(isSingleLink('What was new this week?')).toBe(false)
})
