import React from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../../src/App'
import { ContributionChart, ConfusionMatrix, ModelComparison, RiskGauge } from '../../src/components/charts/charts'
import ScannerView from '../../src/components/ScannerView'
import { ErrorBoundary } from '../../src/components/ui'
import { cleanDoi, contribution, isDoi, longDate, oneIn, pct } from '../../src/lib/format'

const reply = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))

const factor = (feature, contribution) => ({
  feature, label: `Label ${feature}`, contribution, abs_contribution: Math.abs(contribution), explanation: `About ${feature}.`, availability_status: 'calculated' })
const RESULT = {
  input_mode: 'doi',
  paper_metadata: { title: 'A paper', authors_display: 'Ana One', journal: 'J', doi: '10.5555/x', publication_date: '2016-05-04', retrieval_status: 'complete', metadata_sources: ['OpenAlex', 'Crossref'], known_retraction_notice: null },
  eligibility: { status: 'eligible', label: 'Eligible', score_mode: 'full', summary: 'It meets the criteria.', reasons: [], study_role: null },
  observation: { observation_date: '2018-05-04', within_validated_range: true, note: 'Measured at 24 months.' },
  prediction: { risk_score: 42.5, risk_level: 'Moderate', guidance: 'Look closer.', disclaimer: 'This is not proof of misconduct.', model_name: 'Calibrated Model', prediction_timestamp: '2026-01-01T00:00:00Z', operating_thresholds: { moderate_min: 20, high_min: 50 }, category_evidence: { papers: 40, retracted: 10, observed_rate: 0.25, ci: [0.14, 0.4] }, evaluation_context: null },
  data_completeness: { available_count: 13, total_count: 14 },
  explanations: { summary: 'Summary.', caveat: 'Not a cause.', unit: 'log-odds', factors: [factor('a', 0.5), factor('b', -0.2)], all_factors: [factor('a', 0.5), factor('b', -0.2), factor('c', 0)] },
  signals: Object.fromEntries(['author_signals', 'citation_network', 'journal_metadata'].map((k) => [k, { items: [
    { key: k, label: `Signal ${k}`, description: 'd', display_value: 'Unavailable', status: 'unavailable', note: 'No data found', measured_at: 'Now', source: 'S' }] }])),
  signature: 's',
}

/** Replaces XMLHttpRequest: reports 40% sent, then answers when finish() is called. */
function stubUpload(payload, status = 200) {
  const requests = []
  global.XMLHttpRequest = class {
    upload = {}
    open() {}
    abort() { this.onabort?.() }
    send(body) {
      Object.assign(this, { body, status, responseText: JSON.stringify(payload), finish: () => act(() => { this.onload() }) })
      requests.push(this)
      act(() => this.upload.onprogress({ lengthComputable: true, loaded: 40, total: 100 }))
    }
  }
  return requests
}

beforeEach(() => { window.scrollTo = vi.fn(); global.fetch = vi.fn() })
afterEach(cleanup)

test('DOI helpers', () => {
  expect(cleanDoi(' https://doi.org/10.1000/abc ')).toBe('10.1000/abc')
  expect(cleanDoi('doi: 10.1000/abc')).toBe('10.1000/abc')
  expect(isDoi('10.1000/abc')).toBe(true)
  expect(isDoi('abc')).toBe(false)
  expect(pct(null)).toBe('n/a')
  expect(longDate(null)).toBe('Unavailable')
})

test('an invalid DOI is explained and never sent', async () => {
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.type(screen.getByLabelText('DOI or doi.org link'), 'hello{Enter}')
  expect(screen.getByRole('alert').textContent).toMatch(/not a valid DOI/)
  expect(fetch).not.toHaveBeenCalled()
})

test('a result shows score, category, completeness, wording and signals', async () => {
  fetch.mockImplementation(() => reply(RESULT))
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.type(screen.getByLabelText('DOI or doi.org link'), 'https://doi.org/10.5555/x{Enter}')
  await screen.findByRole('heading', { name: 'A paper' })
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ doi: '10.5555/x' })
  expect(screen.getByRole('heading', { name: 'Retraction Risk Indicator' })).toBeTruthy()
  expect(screen.getByRole('img', { name: /Score 42.5 .* Moderate/ })).toBeTruthy()
  expect(screen.getByText(/13 of 14 signals available/)).toBeTruthy()
  expect(screen.getByText('This is not proof of misconduct.')).toBeTruthy()
  expect(screen.getByText('+0.50')).toBeTruthy()
  expect(screen.getByText('-0.20')).toBeTruthy()

  await userEvent.click(screen.getByRole('button', { name: 'Show all 3 signals' }))
  expect(screen.getByText('Label c')).toBeTruthy()

  const section = screen.getByRole('button', { name: /Author Signals/ })
  expect(section.getAttribute('aria-expanded')).toBe('false')
  await userEvent.click(section)
  expect(screen.getByText('No data found')).toBeTruthy()
})

test('server errors are shown with a request ID and can be retried', async () => {
  fetch.mockImplementationOnce(() => reply({ error: 'Sources are down.', code: 'upstream_unavailable', request_id: 'r-1' }, 503)).mockImplementationOnce(() => reply(RESULT))
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.type(screen.getByLabelText('DOI or doi.org link'), '10.5555/x{Enter}')
  expect((await screen.findByRole('alert')).textContent).toMatch(/Sources are down.*r-1/)
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await screen.findByRole('heading', { name: 'A paper' })
})

test('a network failure is explained', async () => {
  fetch.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')))
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.type(screen.getByLabelText('DOI or doi.org link'), '10.5555/x{Enter}')
  expect((await screen.findByRole('alert')).textContent).toMatch(/could not be reached/)
})

test('unsuitable files are refused before upload', async () => {
  render(<ScannerView maxUploadMb={1} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Upload a PDF' }))
  const input = screen.getByLabelText('PDF file')
  await userEvent.upload(input, new File(['x'], 'a.txt'), { applyAccept: false })
  expect(screen.getByRole('alert').textContent).toMatch(/Choose a PDF/)
  await userEvent.upload(input, new File([new Uint8Array(1100000)], 'big.pdf'))
  expect(screen.getByRole('alert').textContent).toMatch(/limit is 1 MB/)
  expect(fetch).not.toHaveBeenCalled()
})

test('a PDF without a DOI goes through review before analysis', async () => {
  const uploads = stubUpload({ match_status: 'no_match_found', requires_user_confirmation: true, extracted: { title: 'Read title', authors: ['Ana', 'Bo'], references_count: 3 }, candidate_matches: [], file_info: { filename: 'a.pdf', page_count: 2 } })
  fetch.mockImplementationOnce(() => reply({ ...RESULT, input_mode: 'pdf' }))
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Upload a PDF' }))
  await userEvent.upload(screen.getByLabelText('PDF file'), new File(['%PDF-'], 'a.pdf', { type: 'application/pdf' }))
  await userEvent.click(screen.getByRole('button', { name: 'Read this PDF' }))
  expect(uploads[0].body.get('file').name).toBe('a.pdf')
  await waitFor(() => expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('40'))
  uploads[0].finish()
  expect((await screen.findByLabelText('Title')).value).toBe('Read title')
  await userEvent.click(screen.getByRole('button', { name: 'Confirm and analyse' }))
  await screen.findByRole('heading', { name: 'A paper' })
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toMatchObject({ doi: null, confirmed_metadata: { title: 'Read title', authors: ['Ana', 'Bo'] } })
})

test('analytics explains missing results instead of showing numbers', async () => {
  window.location.hash = '#analytics'
  fetch.mockImplementation((url) => (url.endsWith('/health') ? reply({ model_loaded: false }) : reply({ error: 'Not available yet.' }, 503)))
  render(<App />)
  await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/Not available yet/))
  expect(screen.getByText('Model unavailable')).toBeTruthy()
  window.location.hash = ''
})

test('a failed upload is explained', async () => {
  const uploads = stubUpload({ error: 'That PDF is damaged.', code: 'corrupted_pdf', request_id: 'r-2' }, 422)
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Upload a PDF' }))
  await userEvent.upload(screen.getByLabelText('PDF file'), new File(['%PDF-'], 'a.pdf', { type: 'application/pdf' }))
  await userEvent.click(screen.getByRole('button', { name: 'Read this PDF' }))
  uploads[0].finish()
  expect((await screen.findByRole('alert')).textContent).toMatch(/damaged.*r-2/)
})

test('contributions and rare rates are written in readable units', () => {
  expect(contribution(0.046, 'probability')).toBe('+4.6')
  expect(contribution(-0.5, 'log-odds')).toBe('-0.50')
  expect(contribution(-0.0004, 'probability')).toBe('0.0')
  expect(oneIn(0.0007)).toBe('70 in 100,000')
  expect(oneIn(null)).toBe('n/a')
})

test('the gauge names the score and category in text', () => {
  render(<RiskGauge score={42.5} level="Moderate" limits={{ moderate_min: 20, high_min: 50 }} />)
  expect(screen.getByRole('img', { name: /Score 42.5 .* Moderate/ })).toBeTruthy()
})

test('contribution tooltips open on hover and on keyboard focus', () => {
  const f = { ...factor('a', 0.05), formatted_value: '12', description: 'What a means', relative_share_pct: 60 }
  render(<ContributionChart factors={[f]} unit="probability" />)
  const row = screen.getByRole('listitem')
  for (const [open, close] of [[fireEvent.mouseMove, fireEvent.mouseLeave], [fireEvent.focus, fireEvent.blur]]) {
    open(row)
    expect(screen.getByRole('tooltip').textContent).toMatch(/12.*Raised the score.*\+5.0 points.*60%.*What a means/)
    close(row)
    expect(screen.queryByRole('tooltip')).toBeNull()
  }
})

test('the model comparison switches metrics, reports the choice and offers a table', async () => {
  const row = (model, extra) => ({ model, kind: 'candidate', roc_auc: 0.7, pr_auc: 0.4, precision: 0.31, recall: 0.8, f1: 0.5, brier_score: 0.16, cv_pr_auc: 0.45, prevalence: 0.25, ci: { roc_auc: [0.6, 0.8] }, ...extra })
  const onFocus = vi.fn()
  render(<ModelComparison rows={[row('Forest', { selected: true }), row('Rate only', { kind: 'baseline' })]} focus="Forest" onFocus={onFocus} />)
  expect(screen.getByRole('button', { name: /^Forest selected/ }).getAttribute('aria-pressed')).toBe('true')
  await userEvent.click(screen.getByRole('button', { name: /^Rate only baseline/ }))
  expect(onFocus).toHaveBeenCalledWith('Rate only')
  await userEvent.click(screen.getByRole('button', { name: 'At the cut-off' }))
  expect(screen.getAllByText('0.310').length).toBe(2)
  await userEvent.click(screen.getByRole('button', { name: /Show table/ }))
  expect(screen.getByRole('rowheader', { name: 'Forest (selected)' })).toBeTruthy()
})

test('confusion matrix cells explain themselves', () => {
  render(<ConfusionMatrix title="Matrix" matrix={{ tp: 8, fn: 2, tn: 15, fp: 5 }} />)
  fireEvent.focus(screen.getByText('false alarms').closest('td'))
  expect(screen.getByRole('tooltip').textContent).toMatch(/False positives.*5.*25.0%/)
})

test('a crash while drawing a page shows a message instead of a blank screen', () => {
  const quiet = vi.spyOn(console, 'error').mockImplementation(() => {})
  const Broken = () => { throw new Error('boom') }
  render(<ErrorBoundary><Broken /></ErrorBoundary>)
  expect(screen.getByRole('alert').textContent).toMatch(/could not be displayed/)
  quiet.mockRestore()
})

const analyse = async (result) => {
  fetch.mockImplementation(() => reply(result))
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.type(screen.getByLabelText('DOI or doi.org link'), '10.5555/x{Enter}')
  await screen.findByRole('heading', { name: 'A paper' })
}
const blank = { ...RESULT.prediction, risk_level: null, category_evidence: null }

test('a paper that cannot be scored shows the reason and no number', async () => {
  await analyse({ ...RESULT, explanations: null, prediction: { ...blank, risk_score: null },
    eligibility: { status: 'too_recent', label: 'Too recent to score', score_mode: 'withheld', summary: 'No score is given for this paper.', reasons: [{ code: 'too_recent', text: 'It reaches month 24 on 1 March 2028.' }], study_role: null } })
  expect(screen.getByText('Not scored: too recent to score')).toBeTruthy()
  expect(screen.getByText(/1 March 2028/)).toBeTruthy()
  expect(screen.queryByRole('img', { name: /Score/ })).toBeNull()
  expect(screen.queryByText('out of 100')).toBeNull()
  expect(screen.queryByRole('heading', { name: 'What influenced this assessment?' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Download PDF report' })).toBeTruthy()
})

test('an exploratory score has no category', async () => {
  await analyse({ ...RESULT, prediction: blank,
    eligibility: { status: 'outside_period', label: 'Outside the studied period', score_mode: 'exploratory', summary: 'The score is exploratory.', reasons: [{ code: 'outside_period', text: 'It was published in 2021.' }], study_role: null } })
  expect(screen.getByRole('img', { name: 'Score 42.5 on a scale from 0 to 100. Exploratory, no category.' })).toBeTruthy()
  expect(screen.getByText('No category')).toBeTruthy()
  expect(screen.queryByText('Moderate')).toBeNull()
  expect(screen.queryByRole('button', { name: /What does this category mean/ })).toBeNull()
})

test('a filled-in value is never presented as a measurement', () => {
  const f = { ...factor('a', 0.05), availability_status: 'unavailable', formatted_value: 'Unavailable', imputed: true, formatted_imputed_value: '96 days', description: 'd' }
  render(<ContributionChart factors={[f]} unit="probability" />)
  expect(screen.getByText(/Not observed. The model used 96 days, the training median/)).toBeTruthy()
  fireEvent.focus(screen.getByRole('listitem'))
  expect(screen.getByRole('tooltip').textContent).toMatch(/Original valueUnavailable.*Filled in by the model96 days/)
})

test('the homepage opens first, and shows loading and failure instead of invented results', async () => {
  let answer
  fetch.mockImplementation((url) => (url.endsWith('/health') ? reply({ model_loaded: true }) : new Promise((resolve) => { answer = resolve })))
  render(<App />)
  expect(screen.getByRole('heading', { level: 1 }).textContent).toMatch(/Understand Research Retraction Risk/)
  expect(screen.getAllByRole('link', { name: 'Get Started' }).every((a) => a.getAttribute('href') === '#scanner')).toBe(true)
  expect(screen.getByText('Illustrative interface preview')).toBeTruthy()
  const section = screen.getByRole('region', { name: /Measured Machine Learning Performance/ })
  expect(section.textContent).toMatch(/Loading the evaluation results/)
  await act(async () => answer(await reply({ error: 'Not available yet.' }, 503)))
  expect(section.textContent).toMatch(/results are unavailable.*Not available yet/)
  expect(section.textContent).not.toMatch(/\d\.\d/)
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(section.textContent).toMatch(/Loading the evaluation results/)
})
