import React from 'react'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from '../../src/App'
import ScannerView from '../../src/components/ScannerView'
import { cleanDoi, isDoi, longDate, pct } from '../../src/lib/format'

const reply = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))

const factor = (feature, contribution) => ({
  feature, label: `Label ${feature}`, contribution, abs_contribution: Math.abs(contribution), explanation: `About ${feature}.`, availability_status: 'calculated' })
const RESULT = {
  input_mode: 'doi',
  paper_metadata: { title: 'A paper', authors_display: 'Ana One', journal: 'J', doi: '10.5555/x', publication_date: '2016-05-04', retrieval_status: 'complete', metadata_sources: ['OpenAlex', 'Crossref'], known_retraction_notice: null },
  observation: { observation_date: '2018-05-04', within_validated_range: true, note: 'Measured at 24 months.' },
  prediction: { risk_score: 42.5, risk_level: 'Moderate', guidance: 'Look closer.', disclaimer: 'This is not proof of misconduct.', model_name: 'Calibrated Model', prediction_timestamp: '2026-01-01T00:00:00Z', operating_thresholds: { moderate_min: 20, high_min: 50 }, category_evidence: { papers: 40, retracted: 10, observed_rate: 0.25, ci: [0.14, 0.4] }, evaluation_context: null },
  data_completeness: { available_count: 13, total_count: 14 },
  explanations: { summary: 'Summary.', caveat: 'Not a cause.', unit: 'log-odds', factors: [factor('a', 0.5), factor('b', -0.2)], all_factors: [factor('a', 0.5), factor('b', -0.2), factor('c', 0)] },
  signals: Object.fromEntries(['author_signals', 'citation_network', 'journal_metadata'].map((k) => [k, { items: [
    { key: k, label: `Signal ${k}`, description: 'd', display_value: 'Unavailable', status: 'unavailable', note: 'No data found', measured_at: 'Now', source: 'S' }] }])),
  signature: 's',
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
  fetch.mockImplementationOnce(() => reply({ match_status: 'no_match_found', requires_user_confirmation: true, extracted: { title: 'Read title', authors: ['Ana', 'Bo'], references_count: 3 }, candidate_matches: [], file_info: { filename: 'a.pdf', page_count: 2 } }))
    .mockImplementationOnce(() => reply({ ...RESULT, input_mode: 'pdf' }))
  render(<ScannerView maxUploadMb={20} />)
  await userEvent.click(screen.getByRole('tab', { name: 'Upload a PDF' }))
  await userEvent.upload(screen.getByLabelText('PDF file'), new File(['%PDF-'], 'a.pdf', { type: 'application/pdf' }))
  await userEvent.click(screen.getByRole('button', { name: 'Read this PDF' }))
  expect((await screen.findByLabelText('Title')).value).toBe('Read title')
  await userEvent.click(screen.getByRole('button', { name: 'Confirm and analyse' }))
  await screen.findByRole('heading', { name: 'A paper' })
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toMatchObject({ doi: null, confirmed_metadata: { title: 'Read title', authors: ['Ana', 'Bo'] } })
})

test('analytics explains missing results instead of showing numbers', async () => {
  window.location.hash = '#analytics'
  fetch.mockImplementation((url) => (url.endsWith('/health') ? reply({ model_loaded: false }) : reply({ error: 'Not available yet.' }, 503)))
  render(<App />)
  await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/Not available yet/))
  expect(screen.getByText('Model unavailable')).toBeTruthy()
  window.location.hash = ''
})
