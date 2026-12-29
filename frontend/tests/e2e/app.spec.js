import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'

const analyse = async (page, doi = '10.5555/browser-test') => {
  await page.goto('/#scanner')
  await page.getByLabel('DOI or doi.org link').fill(doi)
  await page.getByRole('button', { name: 'Analyse paper' }).click()
}
// A one-page PDF without a DOI.
const pdf = () => {
  const lines = ['A Browser Test Of Invented Documents', 'Ana One, Bo Two', 'Abstract', 'This text exists only for a browser test and is long enough to be read as text.', '1. Introduction', 'Body text for the browser test document.']
  const stream = `BT /F1 12 Tf 72 720 Td 16 TL ${lines.map((l) => `(${l}) Tj T*`).join(' ')} ET`
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>', '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>', `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
  let out = '%PDF-1.4\n'
  const offsets = objects.map((o, i) => { const at = out.length; out += `${i + 1} 0 obj\n${o}\nendobj\n`; return at })
  const xref = out.length
  out += `xref\n0 6\n0000000000 65535 f \n${offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}trailer << /Size 6 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`
  return { name: 'paper.pdf', mimeType: 'application/pdf', buffer: Buffer.from(out, 'latin1') }
}

test('DOI analysis, signals and report download', async ({ page }) => {
  await analyse(page)
  await expect(page.getByRole('heading', { name: 'An invented paper for browser tests' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'What influenced this assessment?' })).toBeVisible()
  for (const name of ['Author Signals', 'Citation Network', 'Journal & Publication Metadata']) await page.getByRole('button', { name }).click()
  await expect(page.getByText('No dates found')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download PDF report' }).click()
  expect((await download).suggestedFilename()).toMatch(/^retractguard_report_.*\.pdf$/)
})

for (const [ending, title, scored] of [['later', 'Exploratory score: outside the studied period', true], ['recent', 'Not scored: too recent to score', false]]) {
  test(`eligibility is explained on screen and in the report: ${ending}`, async ({ page }) => {
    await analyse(page, `10.5555/${ending}`)
    await expect(page.getByText(title)).toBeVisible()
    await expect(page.getByText('out of 100')).toHaveCount(scored ? 1 : 0)
    await expect(page.getByRole('button', { name: /What does this category mean/ })).toHaveCount(0)
    const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
    expect(violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 160)}`)).toEqual([])
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Download PDF report' }).click()
    expect((await download).suggestedFilename()).toMatch(/\.pdf$/)
  })
}

test('unknown DOI', async ({ page }) => {
  await analyse(page, '10.5555/missing')
  await expect(page.getByRole('alert')).toContainText('Paper not found')
})

test('PDF upload, review and analysis', async ({ page }) => {
  await page.goto('/#scanner')
  await page.getByRole('tab', { name: 'Upload a PDF' }).click()
  await page.getByLabel('PDF file').setInputFiles(pdf())
  await page.getByRole('button', { name: 'Read this PDF' }).click()
  await expect(page.getByRole('heading', { name: 'Check the paper’s details' })).toBeVisible()
  await page.getByLabel('Title', { exact: true }).fill('A corrected title')
  await page.getByRole('button', { name: 'Confirm and analyse' }).click()
  await expect(page.getByRole('heading', { name: 'A corrected title' })).toBeVisible()
  await expect(page.getByText(/1 of 14 signals available/)).toBeVisible()
})

test('an analysis survives a visit to another page, and tabs work by keyboard', async ({ page }) => {
  await analyse(page)
  const title = page.getByRole('heading', { name: 'An invented paper for browser tests' })
  await expect(title).toBeVisible()
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Model Analytics' }).click()
  await page.getByRole('tab', { name: 'Models' }).focus()
  for (const name of ['Curves and cut-off', 'Calibration and risk', 'Validation', 'Explainability', 'Data']) {
    await page.keyboard.press('ArrowRight')
    await expect(page.getByRole('tab', { name })).toHaveAttribute('aria-selected', 'true')
  }
  await page.goBack()
  await expect(title).toBeVisible()
})

test('analytics shows the numbers the API returns', async ({ page, request }) => {
  const metrics = await (await request.get('/api/metrics')).json()
  await page.goto('/#analytics')
  await expect(page.getByRole('heading', { name: 'Model Analytics' })).toBeVisible()
  const row = page.getByRole('button', { name: new RegExp(`^${metrics.selection.model} selected`) })
  await expect(row).toContainText(metrics.headline.roc_auc.toFixed(3))
  await expect(row).toContainText(metrics.headline.pr_auc.toFixed(3))
  await page.getByRole('button', { name: /^Show table\s+for Model comparison/ }).click()
  for (const model of metrics.model_comparison) await expect(page.getByRole('row', { name: new RegExp(`^${model.model}`) })).toContainText(model.brier_score.toFixed(3))
})

test('charts answer to hovering, and the cut-off updates the confusion matrix', async ({ page, request }) => {
  const metrics = await (await request.get('/api/metrics')).json()
  await page.goto('/#analytics')
  await page.getByRole('button', { name: /^XGBoost/ }).hover()
  await page.getByRole('button', { name: /^XGBoost/ }).click()
  await expect(page.getByRole('heading', { name: 'XGBoost in detail' })).toBeVisible()
  await page.getByRole('button', { name: 'See its curves' }).click()
  await page.getByLabel('Model', { exact: true }).selectOption(metrics.selection.model)

  await page.getByRole('img', { name: /^ROC curve/ }).hover()
  await expect(page.getByRole('tooltip')).toContainText('False positive rate')
  await expect(page.getByRole('tooltip')).toContainText('Cut-off')

  const matrix = metrics.headline.confusion_matrix
  const flagged = (tp, fp) => page.getByText(`${tp + fp} of ${metrics.headline.n}`, { exact: true })
  await expect(flagged(matrix.tp, matrix.fp)).toBeVisible()
  await page.getByRole('slider').fill('0.4')
  const [, tp, fp] = metrics.headline.operating_points[40]
  await expect(flagged(tp, fp)).toBeVisible()
  await expect(page.getByRole('cell', { name: `${tp} correctly flagged` })).toBeVisible()
  await page.getByRole('button', { name: /^Reset to/ }).click()
  await expect(page.getByRole('cell', { name: `${matrix.tp} correctly flagged` })).toBeVisible()
})

for (const width of [360, 768, 1280]) {
  test(`no sideways scrolling and no accessibility violations at ${width}px`, async ({ page }) => {
    test.setTimeout(60_000)
    const errors = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('console', (m) => m.type() === 'error' && errors.push(m.text()))
    await page.setViewportSize({ width, height: 800 })
    const check = async (where) => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), where).toBeLessThanOrEqual(0)
      // Text that is still fading in has less contrast, so measure the page once it is at rest.
      await page.evaluate(() => Promise.allSettled(document.getAnimations().filter((a) => a.timeline === document.timeline && a.effect.getComputedTiming().iterations !== Infinity).map((a) => a.finished)))
      const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
      expect(violations.map((v) => `${v.id}: ${v.nodes[0].html.slice(0, 160)}`), where).toEqual([])
    }
    await page.goto('/')
    await expect(page.getByText('Most influential signals', { exact: true })).toBeVisible()
    await check('home')
    await analyse(page)
    await expect(page.getByRole('button', { name: 'Download PDF report' })).toBeVisible()
    await check('results')
    await page.goto('/#analytics')
    for (const name of ['Models', 'Curves and cut-off', 'Calibration and risk', 'Validation', 'Explainability', 'Data']) {
      await page.getByRole('tab', { name }).click()
      await check(name)
    }
    await page.goto('/#methodology')
    await expect(page.getByRole('heading', { name: '12. Limitations and responsible use' })).toBeVisible()
    await check('methodology')
    expect(errors).toEqual([])
  })
}

test('the homepage is the landing page and its links open the right pages', async ({ page }) => {
  const main = page.locator('#main')
  const title = { scanner: 'Research Paper Risk Analysis', analytics: 'Model Analytics', methodology: 'Methodology' }
  const opens = async (link, target) => {
    await page.goto('/#home')
    await link.click()
    await expect(page).toHaveURL(new RegExp(`#${target}$`))
    await expect(page.getByRole('heading', { level: 1, name: title[target] })).toBeVisible()
    await expect(page.getByRole('navigation', { name: 'Main' }).locator('[aria-current=page]')).toHaveAttribute('href', `#${target}`)
  }
  await page.goto('/')
  await expect(page.getByRole('heading', { level: 1, name: /Understand Research Retraction Risk/ })).toBeVisible()
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
  await opens(main.getByRole('link', { name: 'Get Started' }).first(), 'scanner')
  await opens(main.getByRole('link', { name: 'Get Started' }).last(), 'scanner')
  await opens(main.getByRole('link', { name: 'Explore Model Analytics' }), 'analytics')
  await opens(main.getByRole('link', { name: 'Explore Full Model Analytics' }), 'analytics')
  await opens(main.getByRole('link', { name: 'See all 14 definitions' }), 'methodology')
  for (const nav of ['Main', 'Footer']) for (const id of Object.keys(title)) await opens(page.getByRole('navigation', { name: nav }).locator(`[href="#${id}"]`), id)
  await expect(page.getByRole('link', { name: /GitHub repository/ })).toHaveAttribute('href', /^https:\/\/github\.com\/.+\/RetractGuard$/)
  await page.goBack()
  await expect(page.getByRole('heading', { level: 1, name: /Understand/ })).toBeVisible()
})

test('homepage figures come from the API, and its charts answer to hovering', async ({ page, request }) => {
  const m = await (await request.get('/api/metrics')).json()
  await page.goto('/')
  const section = page.getByRole('region', { name: 'Built on Measured Machine Learning Performance' })
  for (const key of ['roc_auc', 'pr_auc', 'precision', 'recall', 'f1', 'brier_score']) await expect(section.getByText(m.headline[key].toFixed(3), { exact: true }).first()).toBeVisible()
  await expect(section.getByText(m.dataset.study.papers.toLocaleString('en-GB'), { exact: true })).toBeVisible()
  const model = m.model_comparison.find((r) => r.model === 'XGBoost')
  await section.getByRole('listitem').filter({ hasText: 'XGBoost' }).getByText(model.roc_auc.toFixed(3)).hover()
  await expect(page.getByRole('tooltip')).toContainText(`PR-AUC${model.pr_auc.toFixed(3)}`)
  const top = m.explainability.importance[0]
  await section.getByText((100 * top.mean_abs_shap).toFixed(1), { exact: true }).hover()
  await expect(page.getByRole('tooltip')).toContainText(`${Math.round(100 * top.importance)}%`)
  // The group sizes are written on the page, so they must match the model's schema.
  const sizes = m.feature_definitions.reduce((n, f) => ({ ...n, [f.group]: (n[f.group] || 0) + 1 }), {})
  await expect(page.getByRole('region', { name: 'What Does RetractGuard Analyse?' }).getByText(/^\d+ signals$/)).toHaveText(Object.values(sizes).map((n) => `${n} signals`))
})
