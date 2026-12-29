import React, { useState } from 'react'
import { Search } from 'lucide-react'
import { Button, TextField } from '../ui'

export const EXAMPLES = [
  { doi: '10.1371/journal.pone.0153598', label: 'Weightlessness study (PLOS ONE, 2016)' },
  { doi: '10.1371/journal.pone.0202987', label: 'A retracted paper (PLOS ONE, 2018)' },
  { doi: '10.1038/s41586-021-03819-2', label: 'Outside the studied period: AlphaFold (Nature, 2021)' },
]

export default function DoiForm({ busy, onSubmit, clean, isValid }) {
  const [value, setValue] = useState('')
  const [error, setError] = useState('')

  const submit = (raw) => {
    const doi = clean(raw)
    if (!doi) return setError('Enter a DOI to analyse.')
    if (!isValid(doi)) return setError('That is not a valid DOI. It should look like 10.1038/s41586-021-03819-2.')
    setError('')
    return onSubmit(doi)
  }

  return (
    <form noValidate onSubmit={(event) => { event.preventDefault(); submit(value) }}>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <TextField className="flex-1" label="DOI or doi.org link" mono value={value} error={error} autoComplete="off" spellCheck={false}
          placeholder="10.1038/s41586-021-03819-2" onChange={(e) => { setValue(e.target.value); setError('') }} />
        <Button type="submit" busy={busy} icon={Search} className="sm:mt-[1.625rem]">Analyse paper</Button>
      </div>
      <p className="mt-4 text-sm text-outline">Find the DOI on the first page of the paper or on the journal’s website.</p>
      <p className="mt-2 flex flex-wrap items-center gap-x-4 text-sm text-outline">
        <span>Try an example:</span>
        {EXAMPLES.map((example) => (
          <button key={example.doi} type="button" disabled={busy} onClick={() => { setValue(example.doi); submit(example.doi) }}
            className="min-h-9 text-left text-primary underline decoration-primary/40 underline-offset-4 hover:decoration-primary disabled:opacity-50">
            {example.label}
          </button>
        ))}
      </p>
    </form>
  )
}
