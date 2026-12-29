import React from 'react'
import { ExternalLink } from 'lucide-react'
import { repository } from '../../package.json'
import { Brand } from './ui'

const LINK = 'inline-flex min-h-9 items-center gap-1.5 text-sm text-on-surface-variant transition-colors hover:text-on-surface'

export default function Footer({ views }) {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto grid max-w-6xl gap-8 px-4 py-10 sm:px-6 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)] md:gap-12">
        <div>
          <Brand />
          <p className="mt-2 max-w-sm text-sm leading-relaxed text-outline">Explainable screening of scholarly papers for statistical patterns linked to retraction.</p>
        </div>
        <nav aria-label="Footer">
          <ul>
            {Object.entries(views).filter(([id]) => id !== 'home').map(([id, name]) => <li key={id}><a href={`#${id}`} className={LINK}>{name}</a></li>)}
            {repository?.url && <li><a href={repository.url} target="_blank" rel="noreferrer" className={LINK}>GitHub repository<ExternalLink className="h-3.5 w-3.5" aria-label="(opens in a new tab)" /></a></li>}
          </ul>
        </nav>
        <div className="text-sm">
          <p className="flex min-h-9 items-center text-outline">Data sources</p>
          <ul className="space-y-1.5 text-on-surface-variant">{['Retraction Watch', 'OpenAlex', 'Crossref', 'PubMed'].map((s) => <li key={s}>{s}</li>)}</ul>
        </div>
        <p className="border-t border-line pt-6 text-sm leading-relaxed text-outline md:col-span-3">
          RetractGuard estimates statistical patterns linked to retraction. It does not detect misconduct, and a person should review every result.
        </p>
      </div>
    </footer>
  )
}
