import React, { useState, useRef } from 'react'
import {
  Search,
  Upload,
  FileText,
  X,
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Download,
  Copy,
  Check,
  ExternalLink,
  Loader2,
  Info,
  Users,
  Network,
  BookMarked,
} from 'lucide-react'

const SAMPLE_DOIS = [
  {
    doi: '10.7759/cureus.28875',
    label: 'Cureus (2022) — Retracted Record',
  },
  {
    doi: '10.1038/s41586-021-03819-2',
    label: 'Nature (2021) — AlphaFold 2',
  },
  {
    doi: '10.1103/PhysRevLett.124.041101',
    label: 'Phys. Rev. Lett. (2020) — Astrophysics',
  },
]

const DOI_REGEX = /^10\.\d{4,9}\/[-._;()/:A-Za-z0-9]+$/

function cleanDoiInput(val) {
  return val
    .trim()
    .replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, '')
    .replace(/^doi:/i, '')
    .trim()
}

function formatFileSize(bytes) {
  if (!bytes && bytes !== 0) return ''
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function AvailabilityBadge({ status }) {
  const s = (status || 'unavailable').toLowerCase()
  if (s === 'retrieved') {
    return (
      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-tertiary/10 text-tertiary border border-tertiary/30 uppercase">
        Retrieved
      </span>
    )
  }
  if (s === 'calculated') {
    return (
      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/30 uppercase">
        Calculated
      </span>
    )
  }
  return (
    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-surface-container-highest text-outline border border-outline-variant/40 uppercase">
      Unavailable
    </span>
  )
}

function SignalAccordion({ title, icon: Icon, summaryStatus, summaryTone, defaultOpen = false, children }) {
  const [open, setOpen] = useState(defaultOpen)
  const badgeStyle =
    summaryTone === 'danger'
      ? 'bg-error-container/25 text-error border-error/40'
      : summaryTone === 'warning'
      ? 'bg-amber-400/15 text-amber-400 border-amber-400/35'
      : summaryTone === 'success'
      ? 'bg-tertiary/10 text-tertiary border-tertiary/30'
      : 'bg-surface-container text-on-surface-variant border-outline-variant/35'

  return (
    <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full px-5 py-4 flex items-center justify-between gap-3 text-left hover:bg-surface-container/50 transition-colors"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <Icon className="w-4 h-4 text-primary shrink-0" />
          <span className="text-sm font-semibold text-on-surface">{title}</span>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          {summaryStatus && (
            <span className={`hidden sm:inline-block text-[11px] font-mono px-2.5 py-0.5 rounded-full border ${badgeStyle}`}>
              {summaryStatus}
            </span>
          )}
          {open ? (
            <ChevronUp className="w-4 h-4 text-outline" />
          ) : (
            <ChevronDown className="w-4 h-4 text-outline" />
          )}
        </div>
      </button>
      {open && (
        <div className="px-5 pb-5 pt-2 border-t border-outline-variant/20 space-y-4">
          {children}
        </div>
      )}
    </div>
  )
}

function SignalItemsList({ items }) {
  return (
    <div className="divide-y divide-outline-variant/15">
      {(items || []).map((item) => (
        <div key={item.key} className="py-3 first:pt-1 last:pb-0 flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div className="space-y-0.5 max-w-xl">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-xs font-medium text-on-surface">{item.label}</span>
              <AvailabilityBadge status={item.status} />
            </div>
            <p className="text-[11px] text-outline leading-relaxed">
              Source: {item.source} — {item.calculation}
            </p>
            {item.note && (
              <p className="text-[11px] text-amber-400/90">{item.note}</p>
            )}
          </div>
          <div className="font-mono text-xs font-semibold text-on-surface sm:text-right shrink-0">
            {item.display_value}
          </div>
        </div>
      ))}
    </div>
  )
}

export default function ScannerView({ maxUploadMb = 20 }) {
  // DOI workflow state
  const [doiInput, setDoiInput] = useState('')
  const [doiError, setDoiError] = useState('')

  // PDF workflow state
  const fileInputRef = useRef(null)
  const [dragActive, setDragActive] = useState(false)
  const [selectedFile, setSelectedFile] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [extractionData, setExtractionData] = useState(null)
  const [verifiedForm, setVerifiedForm] = useState({
    doi: '',
    title: '',
    authors: '',
    journal: '',
    publication_year: '',
  })

  // Shared prediction & report state
  const [analyzing, setAnalyzing] = useState(false)
  const [analysisLabel, setAnalysisLabel] = useState('')
  const [apiError, setApiError] = useState('')
  const [result, setResult] = useState(null)
  const [copiedDoi, setCopiedDoi] = useState(false)
  const [downloadingPdf, setDownloadingPdf] = useState(false)

  const handleDoiSubmit = async (overrideDoi) => {
    const raw = typeof overrideDoi === 'string' ? overrideDoi : doiInput
    const cleaned = cleanDoiInput(raw)
    if (!cleaned) {
      setDoiError('Please enter a DOI to analyse.')
      return
    }
    if (!DOI_REGEX.test(cleaned)) {
      setDoiError('Invalid DOI format. Expected format like 10.1038/s41586-021-03819-2.')
      return
    }
    setDoiError('')
    setApiError('')
    setAnalyzing(true)
    setAnalysisLabel(`Retrieving OpenAlex & Crossref records for ${cleaned}...`)
    try {
      const res = await fetch('/api/predict', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ doi: cleaned }),
      })
      const payload = await res.json()
      if (!res.ok) {
        throw new Error(payload.error || `Prediction request failed (HTTP ${res.status})`)
      }
      setResult(payload)
    } catch (err) {
      setResult(null)
      setApiError(err.message || 'Unable to connect to the Flask prediction service.')
    } finally {
      setAnalyzing(false)
      setAnalysisLabel('')
    }
  }

  const validateAndSelectFile = (file) => {
    setApiError('')
    setExtractionData(null)
    if (!file) return

    const isPdfExt = file.name.toLowerCase().endsWith('.pdf')
    if (!isPdfExt) {
      setApiError('Unsupported file format. Please select a valid .pdf research paper.')
      setSelectedFile(null)
      return
    }
    const maxBytes = maxUploadMb * 1024 * 1024
    if (file.size > maxBytes) {
      setApiError(`File exceeds the ${maxUploadMb} MB upload limit (${formatFileSize(file.size)}).`)
      setSelectedFile(null)
      return
    }
    if (file.size === 0) {
      setApiError('Selected PDF file is empty (0 bytes).')
      setSelectedFile(null)
      return
    }
    setSelectedFile(file)
  }

  const handleUploadExtract = async () => {
    if (!selectedFile) return
    setUploading(true)
    setApiError('')
    setExtractionData(null)

    try {
      const formData = new FormData()
      formData.append('file', selectedFile)
      const res = await fetch('/api/upload', {
        method: 'POST',
        body: formData,
      })
      const payload = await res.json()
      if (!res.ok) {
        throw new Error(payload.error || `PDF upload failed (HTTP ${res.status})`)
      }
      setExtractionData(payload)
      const src = payload.verified_metadata || payload.extracted || {}
      setVerifiedForm({
        doi: src.doi || '',
        title: src.title || '',
        authors: Array.isArray(src.authors) ? src.authors.join(', ') : (src.authors || ''),
        journal: src.journal || '',
        publication_year: src.publication_year ? String(src.publication_year) : '',
      })
    } catch (err) {
      setApiError(err.message || 'Failed to upload and extract PDF metadata.')
    } finally {
      setUploading(false)
    }
  }

  const applyCandidateMatch = (cand) => {
    setVerifiedForm({
      doi: cand.doi || '',
      title: cand.title || verifiedForm.title,
      authors: Array.isArray(cand.authors) ? cand.authors.join(', ') : verifiedForm.authors,
      journal: cand.journal || verifiedForm.journal,
      publication_year: cand.publication_year ? String(cand.publication_year) : verifiedForm.publication_year,
    })
  }

  const handleAnalyzeVerifiedPdf = async () => {
    const cleanedDoi = cleanDoiInput(verifiedForm.doi)
    if (cleanedDoi && !DOI_REGEX.test(cleanedDoi)) {
      setApiError('The confirmed DOI format is invalid. Correct it or leave blank if unindexed.')
      return
    }
    setApiError('')
    setAnalyzing(true)
    setAnalysisLabel('Running feature extraction & calibrated ML inference...')
    try {
      const authorsArr = verifiedForm.authors
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)

      const res = await fetch('/api/analyze-document', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          doi: cleanedDoi || null,
          confirmed_metadata: {
            doi: cleanedDoi || null,
            title: verifiedForm.title.trim() || null,
            authors: authorsArr,
            journal: verifiedForm.journal.trim() || null,
            publication_year: verifiedForm.publication_year ? parseInt(verifiedForm.publication_year, 10) : null,
          },
          document_extraction: extractionData
            ? {
                file_info: extractionData.file_info,
                match_status: extractionData.match_status,
                abstract: extractionData.extracted?.abstract,
                references_count: extractionData.extracted?.references_count,
                ocr_used: extractionData.extracted?.ocr_used,
              }
            : null,
        }),
      })
      const payload = await res.json()
      if (!res.ok) {
        throw new Error(payload.error || `Document risk analysis failed (HTTP ${res.status})`)
      }
      setResult(payload)
    } catch (err) {
      setResult(null)
      setApiError(err.message || 'Document analysis failed.')
    } finally {
      setAnalyzing(false)
      setAnalysisLabel('')
    }
  }

  const handleDownloadReport = async () => {
    if (!result) return
    setDownloadingPdf(true)
    setApiError('')
    try {
      const res = await fetch('/api/report', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ analysis: result }),
      })
      if (!res.ok) {
        const errPayload = await res.json().catch(() => ({}))
        throw new Error(errPayload.error || `Report download failed (HTTP ${res.status})`)
      }
      const blob = await res.blob()
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      const safeDoi = (result.paper_metadata?.doi || 'document').replace(/[^a-zA-Z0-9._-]/g, '_')
      a.href = url
      a.download = `retractguard_report_${safeDoi}.pdf`
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.URL.revokeObjectURL(url)
    } catch (err) {
      setApiError(err.message || 'Failed to generate PDF report.')
    } finally {
      setDownloadingPdf(false)
    }
  }

  const handleCopyDoi = (doi) => {
    if (!doi) return
    navigator.clipboard.writeText(doi)
    setCopiedDoi(true)
    setTimeout(() => setCopiedDoi(false), 1800)
  }

  // Gauge geometry
  const pred = result?.prediction
  const meta = result?.paper_metadata
  const comp = result?.data_completeness
  const expl = result?.explanations
  const signals = result?.signals

  const score = typeof pred?.risk_score === 'number' ? pred.risk_score : 0
  const radius = 58
  const circumference = 2 * Math.PI * radius
  const dashOffset = circumference - (circumference * Math.min(100, Math.max(0, score))) / 100
  const riskColor =
    pred?.risk_level === 'High'
      ? '#ffb4ab'
      : pred?.risk_level === 'Moderate'
      ? '#f59e0b'
      : '#4edea3'

  return (
    <div className="space-y-8">
      {/* Page Intro */}
      <section className="space-y-2 max-w-3xl">
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-on-surface">
          Research Paper Retraction Risk Analysis
        </h1>
        <p className="text-sm sm:text-base text-on-surface-variant leading-relaxed">
          Evaluate scholarly publications using verified bibliometric metadata, observation-based 12-month citation activity windows, historical author records, and calibrated machine learning models.
        </p>
      </section>

      {/* Two Clear Input Pathways: DOI & PDF */}
      <section className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Card A: DOI Analysis */}
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-6 flex flex-col justify-between gap-5">
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-semibold text-on-surface flex items-center gap-2">
                <Search className="w-4 h-4 text-primary" />
                Analyse by DOI
              </h2>
              <span className="text-[11px] font-mono text-outline">OpenAlex + Crossref</span>
            </div>
            <p className="text-xs text-on-surface-variant leading-relaxed">
              Enter a Digital Object Identifier (DOI) to fetch genuine publication metadata, citing-work windows, and historical author signals.
            </p>

            <form
              onSubmit={(e) => {
                e.preventDefault()
                handleDoiSubmit()
              }}
              className="space-y-3"
            >
              <div className="flex flex-col sm:flex-row gap-2.5">
                <input
                  type="text"
                  value={doiInput}
                  onChange={(e) => {
                    setDoiInput(e.target.value)
                    if (doiError) setDoiError('')
                  }}
                  placeholder="e.g. 10.1038/s41586-021-03819-2"
                  aria-label="Paper DOI"
                  className="flex-1 bg-surface-container-lowest border border-outline-variant/40 focus:border-primary rounded-lg px-3.5 py-2.5 text-sm font-mono text-on-surface placeholder:text-outline/60 focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={analyzing}
                  className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-primary-container hover:bg-primary text-on-primary-container font-medium text-sm transition-colors disabled:opacity-60 shrink-0"
                >
                  {analyzing ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <Search className="w-4 h-4" />
                  )}
                  <span>Analyse Paper</span>
                </button>
              </div>
              {doiError && (
                <p className="text-xs text-error flex items-center gap-1.5">
                  <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                  <span>{doiError}</span>
                </p>
              )}
            </form>
          </div>

          <div className="pt-3 border-t border-outline-variant/20 space-y-2">
            <span className="text-[11px] font-mono text-outline uppercase tracking-wider">
              Sample DOIs
            </span>
            <div className="flex flex-wrap gap-2">
              {SAMPLE_DOIS.map((s) => (
                <button
                  key={s.doi}
                  type="button"
                  disabled={analyzing}
                  onClick={() => {
                    setDoiInput(s.doi)
                    setDoiError('')
                    handleDoiSubmit(s.doi)
                  }}
                  className="text-[11px] font-mono px-2.5 py-1 rounded-md bg-surface-container hover:bg-surface-container-high border border-outline-variant/30 text-on-surface-variant hover:text-primary transition-colors text-left"
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Card B: PDF Upload Analysis */}
        <div className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-6 flex flex-col justify-between gap-4">
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-semibold text-on-surface flex items-center gap-2">
                <Upload className="w-4 h-4 text-primary" />
                Analyse by PDF Upload
              </h2>
              <span className="text-[11px] font-mono text-outline">Max {maxUploadMb} MB · PDF</span>
            </div>
            <p className="text-xs text-on-surface-variant leading-relaxed">
              Upload a research paper PDF to extract its DOI, title, authors, abstract, and dates, then verify metadata before running the model.
            </p>

            {/* Dropzone */}
            <div
              onDragOver={(e) => {
                e.preventDefault()
                setDragActive(true)
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDragActive(false)
                const dropped = e.dataTransfer?.files?.[0]
                if (dropped) validateAndSelectFile(dropped)
              }}
              onClick={() => fileInputRef.current?.click()}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') fileInputRef.current?.click()
              }}
              className={`border border-dashed rounded-xl p-5 text-center cursor-pointer transition-colors ${
                dragActive
                  ? 'border-primary bg-primary/10'
                  : 'border-outline-variant/50 hover:border-primary/60 bg-surface-container-lowest/70'
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,application/pdf"
                className="hidden"
                onChange={(e) => {
                  const chosen = e.target.files?.[0]
                  if (chosen) validateAndSelectFile(chosen)
                  e.target.value = ''
                }}
              />
              <Upload className="w-6 h-6 text-primary mx-auto mb-2" />
              <p className="text-xs font-medium text-on-surface">
                Drag &amp; drop a PDF paper here, or click to browse
              </p>
              <p className="text-[11px] text-outline mt-1">
                Individual PDF research papers up to {maxUploadMb} MB
              </p>
            </div>

            {/* Selected File Row */}
            {selectedFile && (
              <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-lg bg-surface-container border border-outline-variant/35">
                <div className="flex items-center gap-2.5 min-w-0">
                  <FileText className="w-4 h-4 text-primary shrink-0" />
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-on-surface truncate">{selectedFile.name}</p>
                    <p className="text-[11px] font-mono text-outline">{formatFileSize(selectedFile.size)}</p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="text-[11px] text-on-surface-variant hover:text-on-surface px-2 py-1 rounded bg-surface-container-high"
                  >
                    Replace
                  </button>
                  <button
                    type="button"
                    aria-label="Remove selected file"
                    onClick={() => {
                      setSelectedFile(null)
                      setExtractionData(null)
                    }}
                    className="p-1 text-outline hover:text-error transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>
            )}
          </div>

          <button
            type="button"
            disabled={!selectedFile || uploading || analyzing}
            onClick={handleUploadExtract}
            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-surface-container-high hover:bg-surface-variant border border-outline-variant/40 text-on-surface text-sm font-medium transition-colors disabled:opacity-50"
          >
            {uploading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin text-primary" />
                <span>Uploading &amp; Extracting Metadata...</span>
              </>
            ) : (
              <>
                <FileText className="w-4 h-4 text-primary" />
                <span>Extract &amp; Verify Metadata</span>
              </>
            )}
          </button>
        </div>
      </section>

      {/* PDF Metadata Verification & Confirmation Panel */}
      {extractionData && (
        <section className="bg-surface-container-low border border-primary/35 rounded-xl p-6 space-y-5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-outline-variant/25">
            <div>
              <h3 className="text-base font-semibold text-on-surface">
                Verify Extracted Document Metadata
              </h3>
              <p className="text-xs text-on-surface-variant">
                Confirm or edit the extracted DOI and publication details before running the ML model.
              </p>
            </div>
            <span className="text-xs font-mono px-2.5 py-1 rounded-md bg-surface-container border border-outline-variant/30 text-primary w-fit">
              Status: {extractionData.match_status}
            </span>
          </div>

          {extractionData.extracted?.ocr_note && (
            <div className="p-3 rounded-lg bg-amber-400/10 border border-amber-400/30 text-xs text-amber-300 flex items-start gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{extractionData.extracted.ocr_note}</span>
            </div>
          )}

          {/* Ambiguous Candidate Matches Selection */}
          {extractionData.candidate_matches?.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-medium text-amber-300">
                {extractionData.match_status === 'ambiguous_matches'
                  ? 'Multiple plausible records matched your PDF title. Select the matching record:'
                  : 'Possible Crossref/OpenAlex match found — click to apply or edit below:'}
              </p>
              <div className="grid grid-cols-1 gap-2">
                {extractionData.candidate_matches.map((cand) => (
                  <button
                    key={`${cand.source}-${cand.doi}`}
                    type="button"
                    onClick={() => applyCandidateMatch(cand)}
                    className={`p-3 rounded-lg border text-left transition-colors flex flex-col sm:flex-row sm:items-center justify-between gap-2 ${
                      verifiedForm.doi === cand.doi
                        ? 'bg-primary/10 border-primary/50'
                        : 'bg-surface-container border-outline-variant/30 hover:border-outline-variant'
                    }`}
                  >
                    <div className="space-y-0.5 min-w-0">
                      <p className="text-xs font-medium text-on-surface truncate">{cand.title}</p>
                      <p className="text-[11px] font-mono text-outline">
                        DOI: {cand.doi} · {cand.journal || 'Unknown Journal'} ({cand.publication_year || '—'})
                      </p>
                    </div>
                    <span className="text-[11px] font-mono text-primary shrink-0">
                      Match {(cand.similarity_score * 100).toFixed(0)}% ({cand.source})
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="space-y-1">
              <label className="text-xs font-medium text-on-surface-variant">DOI (Recommended for full API enrichment)</label>
              <input
                type="text"
                value={verifiedForm.doi}
                onChange={(e) => setVerifiedForm({ ...verifiedForm, doi: e.target.value })}
                placeholder="10.xxxx/xxxxx (or leave empty if unindexed)"
                className="w-full bg-surface-container-lowest border border-outline-variant/40 focus:border-primary rounded-lg px-3 py-2 text-xs font-mono text-on-surface focus:outline-none"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-on-surface-variant">Publication Year</label>
              <input
                type="text"
                value={verifiedForm.publication_year}
                onChange={(e) => setVerifiedForm({ ...verifiedForm, publication_year: e.target.value })}
                placeholder="e.g. 2022"
                className="w-full bg-surface-container-lowest border border-outline-variant/40 focus:border-primary rounded-lg px-3 py-2 text-xs font-mono text-on-surface focus:outline-none"
              />
            </div>
            <div className="space-y-1 md:col-span-2">
              <label className="text-xs font-medium text-on-surface-variant">Title</label>
              <input
                type="text"
                value={verifiedForm.title}
                onChange={(e) => setVerifiedForm({ ...verifiedForm, title: e.target.value })}
                className="w-full bg-surface-container-lowest border border-outline-variant/40 focus:border-primary rounded-lg px-3 py-2 text-xs text-on-surface focus:outline-none"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-on-surface-variant">Authors (comma-separated)</label>
              <input
                type="text"
                value={verifiedForm.authors}
                onChange={(e) => setVerifiedForm({ ...verifiedForm, authors: e.target.value })}
                className="w-full bg-surface-container-lowest border border-outline-variant/40 focus:border-primary rounded-lg px-3 py-2 text-xs text-on-surface focus:outline-none"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-on-surface-variant">Journal Name</label>
              <input
                type="text"
                value={verifiedForm.journal}
                onChange={(e) => setVerifiedForm({ ...verifiedForm, journal: e.target.value })}
                className="w-full bg-surface-container-lowest border border-outline-variant/40 focus:border-primary rounded-lg px-3 py-2 text-xs text-on-surface focus:outline-none"
              />
            </div>
          </div>

          {extractionData.extracted?.abstract && (
            <div className="p-3 rounded-lg bg-surface-container border border-outline-variant/25 space-y-1">
              <span className="text-[11px] font-mono text-outline uppercase">Extracted Abstract Excerpt</span>
              <p className="text-xs text-on-surface-variant line-clamp-3 leading-relaxed">
                {extractionData.extracted.abstract}
              </p>
            </div>
          )}

          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2">
            <span className="text-xs font-mono text-outline">
              Pages: {extractionData.file_info?.page_count} · References detected:{' '}
              {extractionData.extracted?.references_count ?? 'Unavailable'}
            </span>
            <button
              type="button"
              disabled={analyzing}
              onClick={handleAnalyzeVerifiedPdf}
              className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-lg bg-primary-container hover:bg-primary text-on-primary-container font-medium text-sm transition-colors disabled:opacity-60"
            >
              {analyzing ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
              <span>Confirm &amp; Run Risk Prediction</span>
            </button>
          </div>
        </section>
      )}

      {/* Genuine Error Alert */}
      {apiError && (
        <div className="p-4 rounded-xl bg-error-container/20 border border-error/40 flex items-start gap-3 text-sm text-error">
          <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">Analysis Error</p>
            <p className="text-xs text-on-surface-variant mt-0.5">{apiError}</p>
          </div>
        </div>
      )}

      {/* Loading Indicator */}
      {analyzing && (
        <div className="py-14 flex flex-col items-center justify-center gap-3 bg-surface-container-low border border-outline-variant/30 rounded-xl">
          <Loader2 className="w-7 h-7 animate-spin text-primary" />
          <p className="text-sm font-mono text-on-surface-variant">{analysisLabel || 'Running analysis...'}</p>
        </div>
      )}

      {/* Results Dashboard */}
      {!analyzing && result && pred && meta && (
        <div className="space-y-6">
          {/* Known Retraction Notice Informational Banner (Separate from ML Score) */}
          {meta.known_retraction_notice && (
            <div className="p-4 rounded-xl bg-error-container/20 border border-error/45 flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-error shrink-0 mt-0.5" />
              <div className="space-y-1 text-xs">
                <p className="font-semibold text-error">
                  Retraction Watch Database Record Found ({meta.known_retraction_notice.retraction_nature || 'Notice'})
                </p>
                <p className="text-on-surface-variant">
                  Notice Date: <span className="font-mono text-on-surface">{meta.known_retraction_notice.retraction_date || 'Unavailable'}</span>
                  {' · '}
                  Reason: <span className="text-on-surface">{meta.known_retraction_notice.reason || 'Unavailable'}</span>
                </p>
              </div>
            </div>
          )}

          {/* 1. Paper Information Section */}
          <section className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-6 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
              <div className="space-y-1">
                <span className="text-[11px] font-mono uppercase tracking-wider text-outline">
                  Publication Record
                </span>
                <h2 className="text-lg sm:text-xl font-semibold text-on-surface leading-snug">
                  {meta.title || 'Unavailable'}
                </h2>
              </div>

              {meta.doi && (
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => handleCopyDoi(meta.doi)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-surface-container hover:bg-surface-container-high border border-outline-variant/35 text-xs font-mono text-on-surface transition-colors"
                  >
                    {copiedDoi ? <Check className="w-3.5 h-3.5 text-tertiary" /> : <Copy className="w-3.5 h-3.5 text-outline" />}
                    <span>{copiedDoi ? 'Copied' : meta.doi}</span>
                  </button>
                  <a
                    href={`https://doi.org/${meta.doi}`}
                    target="_blank"
                    rel="noreferrer"
                    title="Open DOI resolver"
                    className="p-1.5 rounded-lg bg-surface-container hover:bg-surface-container-high border border-outline-variant/35 text-outline hover:text-primary transition-colors"
                  >
                    <ExternalLink className="w-3.5 h-3.5" />
                  </a>
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 pt-2 border-t border-outline-variant/20 text-xs">
              <div>
                <span className="text-outline block">Authors</span>
                <span className="text-on-surface font-medium">{meta.authors_display || 'Unavailable'}</span>
              </div>
              <div>
                <span className="text-outline block">Journal</span>
                <span className="text-on-surface font-medium">{meta.journal || 'Unavailable'}</span>
              </div>
              <div>
                <span className="text-outline block">Publisher</span>
                <span className="text-on-surface font-medium">{meta.publisher || 'Unavailable'}</span>
              </div>
              <div>
                <span className="text-outline block">Publication Year / Date</span>
                <span className="text-on-surface font-mono">
                  {meta.publication_year ?? 'Unavailable'}
                  {meta.publication_date ? ` (${meta.publication_date})` : ''}
                </span>
              </div>
              <div>
                <span className="text-outline block">Open-Access Status</span>
                <span className="text-on-surface font-medium">{meta.open_access_status || 'Unavailable'}</span>
              </div>
              <div>
                <span className="text-outline block">Metadata Sources</span>
                <span className="text-on-surface font-mono">
                  {meta.metadata_sources?.length ? meta.metadata_sources.join(', ') : 'Unavailable'}
                </span>
              </div>
              <div>
                <span className="text-outline block">Retrieval Status</span>
                <span className="text-on-surface font-mono capitalize">{meta.retrieval_status || 'Unavailable'}</span>
              </div>
              <div>
                <span className="text-outline block">DOI</span>
                <span className="text-on-surface font-mono">{meta.doi || 'Unavailable'}</span>
              </div>
            </div>
          </section>

          {/* 2. Main Risk Score Section */}
          <section className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <div className="lg:col-span-5 bg-surface-container-low border border-outline-variant/30 rounded-xl p-6 flex flex-col justify-between gap-5">
              <div className="space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-base font-semibold text-on-surface">
                    RetractGuard Retraction Risk Score
                  </h3>
                  <span
                    className={`text-xs font-mono px-2.5 py-0.5 rounded-full border font-medium ${
                      pred.risk_level === 'High'
                        ? 'bg-error-container/25 border-error/45 text-error'
                        : pred.risk_level === 'Moderate'
                        ? 'bg-amber-400/15 border-amber-400/40 text-amber-400'
                        : 'bg-tertiary/10 border-tertiary/35 text-tertiary'
                    }`}
                  >
                    {pred.risk_level} Risk
                  </span>
                </div>

                <div className="flex flex-col sm:flex-row items-center gap-6 py-2">
                  <div className="relative w-36 h-36 flex items-center justify-center shrink-0">
                    <svg className="w-full h-full -rotate-90" viewBox="0 0 140 140">
                      <circle
                        cx="70"
                        cy="70"
                        r={radius}
                        fill="transparent"
                        stroke="#262a35"
                        strokeWidth="10"
                      />
                      <circle
                        cx="70"
                        cy="70"
                        r={radius}
                        fill="transparent"
                        stroke={riskColor}
                        strokeWidth="10"
                        strokeDasharray={circumference}
                        strokeDashoffset={dashOffset}
                        strokeLinecap="round"
                      />
                    </svg>
                    <div className="absolute inset-0 flex flex-col items-center justify-center">
                      <span className="text-3xl font-semibold font-mono" style={{ color: riskColor }}>
                        {score.toFixed(1)}
                      </span>
                      <span className="text-[11px] font-mono text-outline">out of 100</span>
                    </div>
                  </div>

                  <div className="space-y-2 text-xs">
                    <div>
                      <span className="text-outline block">Deployed Model</span>
                      <span className="font-mono text-on-surface">{pred.model_name}</span>
                    </div>
                    <div>
                      <span className="text-outline block">Prediction Timestamp</span>
                      <span className="font-mono text-on-surface-variant">
                        {new Date(pred.prediction_timestamp).toLocaleString()}
                      </span>
                    </div>
                    <div>
                      <span className="text-outline block">Data Completeness</span>
                      <span className="font-mono text-on-surface">
                        {comp.available_count}/{comp.total_count} features ({comp.completeness_pct}% · {comp.level})
                      </span>
                    </div>
                  </div>
                </div>

                {/* Threshold & Scientific Caveat */}
                <div className="p-3.5 rounded-lg bg-surface-container border border-outline-variant/25 space-y-1.5 text-xs text-on-surface-variant">
                  <div className="flex items-start gap-2">
                    <Info className="w-4 h-4 text-primary shrink-0 mt-0.5" />
                    <p className="leading-relaxed">{pred.disclaimer}</p>
                  </div>
                  <p className="text-[11px] font-mono text-outline pl-6">
                    Bands: 0–29.9 Low · 30.0–59.9 Moderate · 60.0–100 High
                  </p>
                </div>
              </div>

              <button
                type="button"
                disabled={downloadingPdf}
                onClick={handleDownloadReport}
                className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-surface-container-high hover:bg-surface-variant border border-outline-variant/45 text-sm font-medium text-on-surface transition-colors disabled:opacity-60"
              >
                {downloadingPdf ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin text-primary" />
                    <span>Generating PDF Report...</span>
                  </>
                ) : (
                  <>
                    <Download className="w-4 h-4 text-primary" />
                    <span>Download Report (PDF)</span>
                  </>
                )}
              </button>
            </div>

            {/* 3. Key Factors Influencing the Prediction (Genuine SHAP) */}
            <div className="lg:col-span-7 bg-surface-container-low border border-outline-variant/30 rounded-xl p-6 space-y-4">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1">
                <div>
                  <h3 className="text-base font-semibold text-on-surface">
                    Key Factors Influencing the Prediction
                  </h3>
                  <p className="text-xs text-on-surface-variant">
                    Model-specific feature attributions ({expl?.method}). Associations do not establish causation.
                  </p>
                </div>
              </div>

              <div className="space-y-3">
                {(expl?.factors || []).map((f) => {
                  const isInc = f.direction === 'increases_risk'
                  const isDec = f.direction === 'decreases_risk'
                  const barColor = isInc ? 'bg-error' : isDec ? 'bg-tertiary' : 'bg-outline'
                  return (
                    <div
                      key={f.feature}
                      className="p-3 rounded-lg bg-surface-container border border-outline-variant/20 space-y-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-medium text-on-surface">{f.label}</span>
                          <AvailabilityBadge status={f.availability_status} />
                        </div>
                        <div className="flex items-center gap-3 font-mono">
                          <span className="text-on-surface-variant">Value: {f.formatted_value}</span>
                          <span className={isInc ? 'text-error font-semibold' : isDec ? 'text-tertiary font-semibold' : 'text-outline'}>
                            {f.contribution >= 0 ? `+${f.contribution.toFixed(3)}` : f.contribution.toFixed(3)}
                          </span>
                        </div>
                      </div>

                      <div className="w-full h-1.5 rounded-full bg-surface-container-highest overflow-hidden">
                        <div
                          className={`h-full rounded-full ${barColor}`}
                          style={{ width: `${Math.min(100, Math.max(4, f.relative_share_pct * 2.2))}%` }}
                        />
                      </div>

                      <p className="text-[11px] text-on-surface-variant leading-relaxed">
                        {f.explanation}
                      </p>
                    </div>
                  )
                })}
              </div>
            </div>
          </section>

          {/* 4. Three Clean Expandable Sections */}
          {signals && (
            <section className="space-y-3">
              <h3 className="text-sm font-semibold text-on-surface-variant uppercase tracking-wider font-mono pt-1">
                Detailed Signal Breakdown
              </h3>

              <SignalAccordion
                title="Author Signals"
                icon={Users}
                summaryStatus={signals.author_signals?.summary_status}
                summaryTone={signals.author_signals?.summary_tone}
              >
                <SignalItemsList items={signals.author_signals?.items} />
              </SignalAccordion>

              <SignalAccordion
                title="Citation Network"
                icon={Network}
                summaryStatus={signals.citation_network?.summary_status}
                summaryTone={signals.citation_network?.summary_tone}
              >
                {signals.citation_network?.observation_windows?.retrieval_date && (
                  <div className="p-3 rounded-lg bg-surface-container border border-outline-variant/25 text-xs font-mono text-on-surface-variant space-y-1">
                    <div>
                      Retrieval Date: <span className="text-on-surface">{signals.citation_network.observation_windows.retrieval_date}</span>
                      {' · '}
                      Trend: <span className="text-primary capitalize">{signals.citation_network.citation_activity_trend}</span>
                    </div>
                    <div className="text-[11px] text-outline">
                      Latest 12m: [{signals.citation_network.observation_windows.latest_window?.start} to{' '}
                      {signals.citation_network.observation_windows.latest_window?.end}] · Preceding 12m: [
                      {signals.citation_network.observation_windows.preceding_window?.start} to{' '}
                      {signals.citation_network.observation_windows.preceding_window?.end}]
                      {signals.citation_network.observation_windows.truncated_at_limit &&
                        ` · Paginated cap reached (API 24m total: ${signals.citation_network.observation_windows.api_reported_24m_total})`}
                    </div>
                  </div>
                )}
                <SignalItemsList items={signals.citation_network?.items} />
              </SignalAccordion>

              <SignalAccordion
                title="Journal & Publication Metadata"
                icon={BookMarked}
                summaryStatus={signals.journal_metadata?.summary_status}
                summaryTone={signals.journal_metadata?.summary_tone}
              >
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 p-3 rounded-lg bg-surface-container border border-outline-variant/25 text-xs">
                  <div>
                    <span className="text-outline block">Journal Name</span>
                    <span className="text-on-surface font-medium">{signals.journal_metadata?.journal_name}</span>
                  </div>
                  <div>
                    <span className="text-outline block">Publisher</span>
                    <span className="text-on-surface font-medium">{signals.journal_metadata?.publisher}</span>
                  </div>
                  <div>
                    <span className="text-outline block">Crossref Received Date</span>
                    <span className="text-on-surface font-mono">{signals.journal_metadata?.received_date}</span>
                  </div>
                  <div>
                    <span className="text-outline block">Crossref Accepted Date</span>
                    <span className="text-on-surface font-mono">{signals.journal_metadata?.accepted_date}</span>
                  </div>
                </div>
                <SignalItemsList items={signals.journal_metadata?.items} />
              </SignalAccordion>
            </section>
          )}
        </div>
      )}
    </div>
  )
}
