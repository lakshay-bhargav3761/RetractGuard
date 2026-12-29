import React from 'react'
import { RiskGauge } from '../charts/charts'
import { RiskLevel } from '../ui'

// Invented values that only show what a result looks like. They are labelled as such on the page.
const SAMPLE = {
  score: 31, level: 'Moderate', limits: { moderate_min: 23, high_min: 39 },
  signals: [['Self-citation share', 0.8], ['Earlier retractions', -0.62], ['Journal’s earlier rate', 0.4], ['Citations received', -0.24]],
}

function Bar({ label, size }) {
  const raised = size > 0
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-center gap-3 py-1.5 text-xs">
      <span className="text-on-surface-variant">{label}<span className="sr-only">: {raised ? 'raises' : 'lowers'} the score</span></span>
      <span aria-hidden="true" className="relative h-2">
        <span className="absolute -inset-y-1 left-1/2 w-px bg-outline-variant" />
        <span className={`absolute inset-y-0 ${raised ? 'left-1/2 rounded-r bg-raised' : 'right-1/2 rounded-l bg-lowered'}`} style={{ width: `${50 * Math.abs(size)}%` }} />
      </span>
    </li>
  )
}

/** A small copy of a scanner result, built from the scanner's own parts. */
export default function HeroPreview() {
  return (
    <figure className="card rise mx-auto w-full max-w-md p-5 sm:p-6">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-line pb-4">
        <span className="text-sm font-semibold">Illustrative interface preview</span>
        <span className="text-xs text-outline">Example values, not a real paper</span>
      </figcaption>
      <div className="grid gap-6 pt-5 min-[420px]:grid-cols-[150px_minmax(0,1fr)] min-[420px]:items-center">
        <div className="mx-auto w-[150px] text-center">
          <RiskGauge score={SAMPLE.score} level={SAMPLE.level} limits={SAMPLE.limits} />
          <RiskLevel level={SAMPLE.level} className="text-sm" />
        </div>
        <div>
          <p className="text-sm font-medium">What influenced it</p>
          <ul className="mt-2">{SAMPLE.signals.map(([label, size]) => <Bar key={label} label={label} size={size} />)}</ul>
          <p aria-hidden="true" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-outline">
            <span className="flex items-center gap-1.5"><span className="h-2 w-3 rounded-sm bg-lowered" />Lowers</span>
            <span className="flex items-center gap-1.5"><span className="h-2 w-3 rounded-sm bg-raised" />Raises</span>
          </p>
        </div>
      </div>
      <div className="mt-6 border-t border-line pt-4">
        <p className="flex justify-between gap-4 text-xs"><span className="text-outline">Signals analysed</span><span>14</span></p>
        <div aria-hidden="true" className="mt-2 flex gap-1">{Array.from({ length: 14 }, (_, i) => <span key={i} className="h-1.5 flex-1 rounded-full bg-primary" />)}</div>
      </div>
    </figure>
  )
}
