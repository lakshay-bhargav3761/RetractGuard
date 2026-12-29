import React, { useEffect, useRef, useState } from 'react'
import { FileSearch, ListChecks, ScanSearch } from 'lucide-react'
import { analyseDocument, predictDoi, uploadPdf } from '../lib/api'
import { cleanDoi, isDoi } from '../lib/format'
import DoiForm from './scanner/DoiForm'
import PdfForm from './scanner/PdfForm'
import PdfReview from './scanner/PdfReview'
import Results from './scanner/Results'
import { Button, Card, Notice, Skeleton, Tabs } from './ui'

const MODES = [{ id: 'doi', label: 'Analyse by DOI' }, { id: 'pdf', label: 'Upload a PDF' }]
const STEPS = [
  [FileSearch, 'Find the record', 'The DOI is looked up in OpenAlex, Crossref and Retraction Watch.'],
  [ListChecks, 'Measure 14 signals', 'Authors, citations and journal, as they stood 24 months after publication.'],
  [ScanSearch, 'Explain the score', 'You see which signals raised or lowered it, and which were unavailable.'],
]

function LoadingResult({ label, progress, onCancel }) {
  return (
    <Card as="div" className="mt-6" aria-busy="true">
      <div className="flex items-center justify-between gap-4">
        <p role="status" className="text-sm text-on-surface-variant">{label}</p>
        <Button variant="quiet" onClick={onCancel}>Cancel</Button>
      </div>
      {progress != null && (
        <div role="progressbar" aria-label="Upload" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(100 * progress)} className="mt-3 h-1.5 overflow-hidden rounded-full bg-surface-container-high">
          <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${100 * progress}%` }} />
        </div>
      )}
      <Skeleton className="mt-6 h-7 w-4/5" />
      <Skeleton className="mt-3 h-4 w-1/2" />
      <div className="mt-8 grid gap-8 sm:grid-cols-[180px_1fr]">
        <Skeleton className="mx-auto h-40 w-40 !rounded-full" />
        <div className="space-y-4">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-4 w-full" />)}</div>
      </div>
    </Card>
  )
}

export default function ScannerView({ maxUploadMb }) {
  const [mode, setMode] = useState('doi')
  const [busy, setBusy] = useState(null) // null | 'extract' | 'analyse'
  const [error, setError] = useState(null)
  const [extraction, setExtraction] = useState(null)
  const [result, setResult] = useState(null)
  const [sent, setSent] = useState(null) // share of the PDF uploaded so far
  const controller = useRef(null)
  const output = useRef(null)

  useEffect(() => () => controller.current?.abort(), [])
  useEffect(() => {
    if (result || extraction) output.current?.focus({ preventScroll: false })
  }, [result, extraction])

  const run = async (kind, task, retry) => {
    controller.current?.abort()
    const current = new AbortController()
    controller.current = current
    setBusy(kind)
    setError(null)
    setResult(null)
    try {
      return await task(current.signal)
    } catch (cause) {
      if (cause.name !== 'AbortError') setError({ message: cause.message, code: cause.code, requestId: cause.requestId, retry })
      return null
    } finally {
      if (controller.current === current) setBusy(null)
    }
  }

  const analyseDoi = async (doi) => {
    const data = await run('analyse', (signal) => predictDoi(doi, signal), () => analyseDoi(doi))
    if (data) setResult(data)
  }
  const extract = async (file) => {
    setExtraction(null)
    setSent(0)
    const data = await run('extract', (signal) => uploadPdf(file, signal, setSent), () => extract(file))
    if (data) setExtraction(data)
  }
  const analysePdf = async (body) => {
    const data = await run('analyse', (signal) => analyseDocument(body, signal), () => analysePdf(body))
    if (data) {
      setExtraction(null)
      setResult(data)
    }
  }
  const reset = () => {
    controller.current?.abort()
    setBusy(null)
    setError(null)
    setExtraction(null)
    setResult(null)
  }

  return (
    <div className="mx-auto max-w-4xl">
      <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Research Paper Risk Analysis</h1>
      <p className="mt-3 max-w-2xl leading-relaxed text-on-surface-variant">
        Compare a paper’s authorship, citation and journal record with papers that were later retracted. The result is a
        statistical indicator, not a judgement of the research.
      </p>

      <Card as="div" className="mt-8">
        <div className="sm:max-w-sm"><Tabs variant="segment" tabs={MODES} active={mode} idBase="input" label="Choose how to provide the paper" onChange={(id) => { setMode(id); reset() }} /></div>
        <div role="tabpanel" id="input-panel" aria-labelledby={`input-tab-${mode}`} className="pt-6">
          {mode === 'doi'
            ? <DoiForm busy={busy === 'analyse'} onSubmit={analyseDoi} clean={cleanDoi} isValid={isDoi} />
            : <PdfForm busy={busy === 'extract'} disabled={busy === 'analyse'} maxMb={maxUploadMb} onSubmit={extract} onClear={reset} />}
        </div>
      </Card>

      {!busy && !error && !extraction && !result && (
        <ol className="mt-10 grid gap-8 sm:grid-cols-3">
          {STEPS.map(([Icon, title, text]) => (
            <li key={title}>
              <Icon className="h-5 w-5 text-primary" aria-hidden="true" />
              <p className="mt-3 text-sm font-medium">{title}</p>
              <p className="mt-1 text-sm leading-relaxed text-outline">{text}</p>
            </li>
          ))}
        </ol>
      )}

      {error && (
        <div className="mt-6">
          <Notice tone="error" title={error.code === 'doi_not_found' ? 'Paper not found' : 'The analysis did not finish'}
            action={error.retry && !['doi_not_found', 'invalid_doi'].includes(error.code) && <Button variant="secondary" onClick={error.retry}>Try again</Button>}>
            <p>{error.message}</p>
            {error.requestId && <p className="mt-1 text-outline">Request ID: {error.requestId}</p>}
          </Notice>
        </div>
      )}

      {busy === 'extract' && <LoadingResult label={sent < 1 ? `Uploading the PDF: ${Math.round(100 * sent)}%` : 'Reading the PDF and looking for its record.'} progress={sent < 1 ? sent : null} onCancel={reset} />}
      {busy === 'analyse' && <LoadingResult label="Collecting records from OpenAlex, Crossref and PubMed. This can take up to 30 seconds." onCancel={reset} />}

      <div ref={output} tabIndex={-1} className="scroll-mt-28 outline-none">
        {!busy && extraction && <PdfReview extraction={extraction} onConfirm={analysePdf} />}
        {!busy && result && <Results result={result} />}
      </div>
    </div>
  )
}
