import React, { useRef, useState } from 'react'
import { FileText, FileUp, X } from 'lucide-react'
import { fileSize } from '../../lib/format'
import { Button } from '../ui'

export default function PdfForm({ busy, disabled, maxMb, onSubmit, onClear }) {
  const input = useRef(null)
  const [file, setFile] = useState(null)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)

  const choose = (candidate) => {
    if (!candidate) return
    onClear()
    setFile(null)
    if (!candidate.name.toLowerCase().endsWith('.pdf')) return setError('Choose a PDF file. Other formats are not supported.')
    if (candidate.size === 0) return setError('That file is empty. Choose another PDF.')
    if (candidate.size > maxMb * 1024 ** 2) return setError(`That file is ${fileSize(candidate.size)}. The limit is ${maxMb} MB.`)
    setError('')
    return setFile(candidate)
  }

  return (
    <div>
      <input ref={input} type="file" accept=".pdf,application/pdf" className="sr-only" tabIndex={-1} aria-label="PDF file"
        onChange={(event) => { choose(event.target.files?.[0]); event.target.value = '' }} />
      {file ? (
        <div className="flex items-center gap-3 rounded-lg border border-outline-variant bg-surface px-4 py-3">
          <FileText className="h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{file.name}</p>
            <p className="text-sm text-outline">{fileSize(file.size)}</p>
          </div>
          <button type="button" aria-label={`Remove ${file.name}`} onClick={() => { setFile(null); onClear() }}
            className="flex h-11 w-11 items-center justify-center rounded-lg text-outline hover:text-on-surface">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      ) : (
        <button type="button" onClick={() => input.current.click()}
          onDragOver={(event) => { event.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)}
          onDrop={(event) => { event.preventDefault(); setDragging(false); choose(event.dataTransfer.files?.[0]) }}
          className={`flex w-full flex-col items-center gap-1 rounded-lg border border-dashed px-4 py-9 text-sm transition-colors ${
            dragging ? 'border-primary bg-surface-container' : 'border-outline-variant bg-surface hover:border-outline'}`}>
          <FileUp className="mb-2 h-6 w-6 text-primary" aria-hidden="true" />
          <span className="font-medium text-on-surface">Choose a PDF or drop it here</span>
          <span className="text-outline">One paper, up to {maxMb} MB</span>
        </button>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-raised-text">{error}</p>}
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3">
        <Button busy={busy} disabled={!file || disabled} onClick={() => onSubmit(file)}>Read this PDF</Button>
        <p className="text-sm text-outline">The file is deleted from the server as soon as it has been read.</p>
      </div>
    </div>
  )
}
