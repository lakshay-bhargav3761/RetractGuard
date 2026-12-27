import React, { useState } from 'react'
import { cleanDoi, isDoi, pct } from '../../lib/format'
import { Button, Notice, TextField } from '../ui'

const STATUS = {
  doi_verified: ['info', 'The DOI in this PDF matches a published record.'],
  doi_title_mismatch: ['error', 'The DOI found in this PDF belongs to a paper with a different title. Check it before continuing.'],
  doi_unverified: ['error', 'A DOI was found, but no published record could be confirmed for it. Check it for typing errors.'],
  title_matched_single: ['info', 'No DOI was found. One published record closely matches the title. Confirm that it is the same paper.'],
  ambiguous_matches: ['info', 'No DOI was found, and several records have a similar title. Choose the right one, or enter the details yourself.'],
  no_match_found: ['error', 'No published record matches this PDF. Without a DOI, only the number of authors can be scored.'],
  extracted_only: ['error', 'Neither a DOI nor a title could be read. Enter the details below.'],
}
const toForm = (record = {}) => ({
  doi: record.doi || '', title: record.title || '', authors: (record.authors || []).join(', '),
  journal: record.journal || '', publication_year: record.publication_year ? String(record.publication_year) : '',
})

export default function PdfReview({ extraction, onConfirm }) {
  const { extracted, match_status: status, candidate_matches: candidates = [], file_info: file } = extraction
  const [form, setForm] = useState(() => toForm(extraction.verified_metadata || extracted))
  const [error, setError] = useState('')
  const [tone, message] = STATUS[status] || STATUS.extracted_only
  const field = (name) => ({ value: form[name], onChange: (event) => { setError(''); setForm({ ...form, [name]: event.target.value }) } })

  const submit = (event) => {
    event.preventDefault()
    const doi = cleanDoi(form.doi)
    if (doi && !isDoi(doi)) return setError('That is not a valid DOI. Correct it, or leave it empty.')
    if (!doi && !form.title.trim()) return setError('Enter a DOI or a title.')
    return onConfirm({
      doi: doi || null,
      confirmed_metadata: {
        doi: doi || null, title: form.title.trim() || null, journal: form.journal.trim() || null,
        authors: form.authors.split(',').map((a) => a.trim()).filter(Boolean),
        publication_year: Number.parseInt(form.publication_year, 10) || null,
      },
      document_extraction: { file_info: file, match_status: status, extracted: { references_count: extracted?.references_count, ocr_used: extracted?.ocr_used } },
    })
  }

  return (
    <form onSubmit={submit} noValidate className="mt-12">
      <h2 className="text-lg font-semibold">Check the paper’s details</h2>
      <p className="mt-1 text-sm text-outline">{file.filename}, {file.page_count} {file.page_count === 1 ? 'page' : 'pages'}</p>
      <div className="mt-5"><Notice tone={tone}><p>{message}</p>{extracted?.ocr_note && <p className="mt-1">{extracted.ocr_note}</p>}</Notice></div>

      {candidates.length > 0 && (
        <fieldset className="mt-6">
          <legend className="text-sm font-medium">Possible records</legend>
          <div className="mt-2 divide-y divide-outline-variant/50 border-y border-outline-variant/50">
            {candidates.map((candidate) => (
              <label key={candidate.doi} className="flex cursor-pointer gap-3 py-3.5 hover:bg-surface-container-low">
                <input type="radio" name="candidate" className="mt-1 h-4 w-4 accent-primary" checked={form.doi === candidate.doi} onChange={() => setForm(toForm(candidate))} />
                <span className="min-w-0 text-sm">
                  <span className="block font-medium text-on-surface">{candidate.title}</span>
                  <span className="block break-words text-outline">
                    {[candidate.journal, candidate.publication_year, candidate.doi].filter(Boolean).join(', ')}. Title similarity {pct(candidate.similarity_score)}.
                  </span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      )}

      <div className="mt-6 grid gap-5 sm:grid-cols-2">
        <TextField label="DOI" mono error={error} hint="Needed to look up citations and author history." {...field('doi')} />
        <TextField label="Publication year" inputMode="numeric" {...field('publication_year')} />
        <TextField label="Title" className="sm:col-span-2" {...field('title')} />
        <TextField label="Authors, separated by commas" {...field('authors')} />
        <TextField label="Journal" {...field('journal')} />
      </div>
      <Button type="submit" className="mt-6">Confirm and analyse</Button>
    </form>
  )
}
