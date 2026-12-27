import React, { useRef, useState } from 'react'
import { num, pct, range } from '../../lib/format'

const AXIS = '#6f6e80'
const GRID = '#262a35'
const TEXT = '#a9a7b8'
export const ACCENT = '#7c80f2'
export const WARM = '#d9784a'
export const COOL = '#3f93d6'
const QUIET = '#5a5c6e'

function useTooltip() {
  const box = useRef(null)
  const [tip, setTip] = useState(null)
  const show = (content) => (event) => {
    const area = box.current.getBoundingClientRect()
    const target = event.currentTarget.getBoundingClientRect()
    const x = event.clientX ? event.clientX - area.left : target.left + target.width / 2 - area.left
    const y = event.clientY ? event.clientY - area.top : target.top - area.top
    setTip({ content, x: Math.min(Math.max(x, 90), Math.max(area.width - 90, 90)), y })
  }
  const bubble = tip && (
    <div role="status" style={{ left: tip.x, top: tip.y - 12 }}
      className="pointer-events-none absolute z-10 w-max max-w-[220px] -translate-x-1/2 -translate-y-full rounded-md border border-outline-variant bg-surface-container-high px-3 py-2 text-xs leading-relaxed text-on-surface shadow-lg">
      {tip.content}
    </div>
  )
  return { box, bubble, show, hide: () => setTip(null) }
}

function Figure({ title, note, legend, children }) {
  return (
    <figure className="min-w-0">
      <figcaption>
        <p className="text-sm font-medium text-on-surface">{title}</p>
        {note && <p className="mt-0.5 text-sm leading-relaxed text-outline">{note}</p>}
      </figcaption>
      {legend && (
        <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-on-surface-variant">
          {legend.map((item) => (
            <li key={item.label} className="flex items-center gap-2">
              <svg width="16" height="8" aria-hidden="true">
                <line x1="0" y1="4" x2="16" y2="4" stroke={item.color} strokeWidth={item.thin ? 1.5 : 3} strokeDasharray={item.dash} />
              </svg>
              {item.label}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3">{children}</div>
    </figure>
  )
}

const P = { l: 40, r: 12, t: 10, b: 38, w: 360, h: 290 }
const sx = (v) => P.l + v * (P.w - P.l - P.r)
const sy = (v) => P.h - P.b - v * (P.h - P.t - P.b)

function UnitAxes({ x, y }) {
  return (
    <g fontSize="11" fill={TEXT}>
      {[0, 0.25, 0.5, 0.75, 1].map((v) => (
        <g key={v}>
          <line x1={sx(0)} x2={sx(1)} y1={sy(v)} y2={sy(v)} stroke={GRID} />
          <text x={P.l - 7} y={sy(v) + 4} textAnchor="end">{v}</text>
          <text x={sx(v)} y={P.h - P.b + 16} textAnchor="middle">{v}</text>
        </g>
      ))}
      <line x1={sx(0)} x2={sx(1)} y1={sy(0)} y2={sy(0)} stroke={AXIS} />
      <text x={sx(0.5)} y={P.h - 4} textAnchor="middle">{x}</text>
      <text transform={`translate(10 ${sy(0.5)}) rotate(-90)`} textAnchor="middle">{y}</text>
    </g>
  )
}

/** ROC or precision-recall curves: the focus model in colour, the rest in grey. */
export function CurveChart({ title, note, rows, curve, focus, xLabel, yLabel, metric, reference }) {
  const { box, bubble, show, hide } = useTooltip()
  const path = (points) => points.map(([a, b], i) => `${i ? 'L' : 'M'}${sx(a).toFixed(1)} ${sy(b).toFixed(1)}`).join('')
  const ordered = [...rows.filter((r) => r.model !== focus), ...rows.filter((r) => r.model === focus)]
  return (
    <Figure title={title} note={note} legend={[
      { label: focus, color: ACCENT }, { label: 'Other models', color: QUIET, thin: true }, { label: 'Baselines', color: QUIET, thin: true, dash: '3 3' }]}>
      <div ref={box} className="relative" onMouseLeave={hide}>
        <svg viewBox={`0 0 ${P.w} ${P.h}`} className="h-auto w-full" role="img" aria-label={`${title}. ${focus}: ${metric.label} ${num(rows.find((r) => r.model === focus)?.[metric.key])}`}>
          <UnitAxes x={xLabel} y={yLabel} />
          {reference === 'diagonal' ? <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke={AXIS} strokeDasharray="2 4" />
            : <line x1={sx(0)} y1={sy(reference)} x2={sx(1)} y2={sy(reference)} stroke={AXIS} strokeDasharray="2 4" />}
          {ordered.map((row) => {
            const main = row.model === focus
            const d = path(row.curves[curve])
            return (
              <g key={row.model} onMouseMove={show(<><b>{row.model}</b><br />{metric.label} {num(row[metric.key])}</>)}>
                <path d={d} fill="none" stroke={main ? ACCENT : QUIET} strokeWidth={main ? 2.5 : 1.3} strokeDasharray={row.kind === 'baseline' ? '3 3' : undefined} strokeLinejoin="round" />
                <path d={d} fill="none" stroke="transparent" strokeWidth="12" />
              </g>
            )
          })}
        </svg>
        {bubble}
      </div>
    </Figure>
  )
}

export function CalibrationChart({ title, note, series }) {
  const { box, bubble, show, hide } = useTooltip()
  const colors = [QUIET, ACCENT]
  return (
    <Figure title={title} note={note} legend={[...series.map((s, i) => ({ label: s.name, color: colors[i], thin: i === 0 })), { label: 'Perfect calibration', color: AXIS, thin: true, dash: '2 4' }]}>
      <div ref={box} className="relative" onMouseLeave={hide}>
        <svg viewBox={`0 0 ${P.w} ${P.h}`} className="h-auto w-full" role="img" aria-label={title}>
          <UnitAxes x="Predicted probability" y="Observed rate" />
          <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke={AXIS} strokeDasharray="2 4" />
          {series.map((s, i) => (
            <g key={s.name}>
              <polyline fill="none" stroke={colors[i]} strokeWidth={i ? 2 : 1.3} points={s.points.map((p) => `${sx(p.predicted)},${sy(p.observed)}`).join(' ')} />
              {s.points.map((p) => (
                <g key={p.predicted} onMouseMove={show(<><b>{s.name}</b><br />Predicted {pct(p.predicted)}, observed {pct(p.observed)}<br />{p.n} papers</>)}>
                  <circle cx={sx(p.predicted)} cy={sy(p.observed)} r="4" fill={colors[i]} stroke="#0f131d" strokeWidth="1.5" />
                  <circle cx={sx(p.predicted)} cy={sy(p.observed)} r="11" fill="transparent" />
                </g>
              ))}
            </g>
          ))}
        </svg>
        {bubble}
      </div>
    </Figure>
  )
}

/** Labelled horizontal bars. HTML layout keeps labels readable at any width. */
export function BarList({ title, note, items, format, max, legend }) {
  const { box, bubble, show, hide } = useTooltip()
  const top = max ?? Math.max(...items.flatMap((i) => i.bars.map((b) => b.value)), 1e-9)
  return (
    <Figure title={title} note={note} legend={legend}>
      <div ref={box} className="relative" onMouseLeave={hide}>
        <ul className="space-y-2.5">
          {items.map((item) => (
            <li key={item.label} className="grid grid-cols-[minmax(0,10.5rem)_1fr] items-center gap-3 text-sm sm:grid-cols-[13rem_1fr]">
              <span className="leading-snug text-on-surface-variant">{item.label}</span>
              <span className="space-y-0.5">
                {item.bars.map((bar) => (
                  <span key={bar.name || 'v'} className="flex items-center gap-2" onMouseMove={show(<><b>{item.label}</b><br />{bar.name ? `${bar.name}: ` : ''}{format(bar.value)}{bar.detail && <><br />{bar.detail}</>}</>)}>
                    <span className="h-2.5 min-w-px rounded-r" style={{ width: `calc((100% - 3.75rem) * ${Math.max(0, bar.value) / top})`, background: bar.color || ACCENT }} />
                    <span className="text-xs tabular-nums text-on-surface">{format(bar.value)}</span>
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ul>
        {bubble}
      </div>
    </Figure>
  )
}

/** Point estimate with its 95% interval for each evaluation setting. */
export function IntervalList({ title, note, rows, metric, reference }) {
  const { box, bubble, show, hide } = useTooltip()
  return (
    <Figure title={title} note={note} legend={[{ label: 'Estimate and 95% interval', color: ACCENT }, { label: reference.label, color: TEXT, thin: true }]}>
      <div ref={box} className="relative" onMouseLeave={hide}>
        <ul className="space-y-3">
          {rows.map((row) => {
            const [low, high] = row.ci[metric]
            const base = reference.value(row)
            return (
              <li key={row.name} onMouseMove={show(<><b>{row.name}</b><br />{num(row[metric], 2)} ({range(row.ci[metric])})<br />{row.n} papers, {row.positives} retracted</>)}>
                <div className="flex justify-between gap-3 text-sm">
                  <span className="text-on-surface-variant">{row.name}</span>
                  <span className="shrink-0 tabular-nums text-on-surface">{num(row[metric], 2)}</span>
                </div>
                <div className="relative mt-1.5 h-3">
                  <span className="absolute inset-x-0 top-1/2 h-px bg-surface-container-highest" />
                  <span className="absolute top-1/2 h-[3px] -translate-y-1/2 rounded" style={{ left: pct(low, 2), width: pct(high - low, 2), background: ACCENT, opacity: 0.55 }} />
                  <span className="absolute top-0 h-3 w-px" style={{ left: pct(base, 2), background: TEXT }} />
                  <span className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full" style={{ left: pct(row[metric], 2), background: ACCENT, boxShadow: '0 0 0 2px #0f131d' }} />
                </div>
              </li>
            )
          })}
        </ul>
        <div className="mt-2 flex justify-between text-xs text-outline"><span>0</span><span>0.5</span><span>1</span></div>
        {bubble}
      </div>
    </Figure>
  )
}

export function ConfusionMatrix({ matrix, title, note }) {
  const total = matrix.tn + matrix.fp + matrix.fn + matrix.tp
  const cell = (value, label) => (
    <td className="w-1/2 border border-outline-variant/50 px-2 py-4 text-center" style={{ background: `rgba(124,128,242,${0.05 + 0.4 * (value / total)})` }}>
      <span className="block text-xl font-semibold tabular-nums text-on-surface">{value}</span>
      <span className="text-xs text-on-surface-variant">{label}</span>
    </td>
  )
  return (
    <Figure title={title} note={note}>
      <table className="w-full max-w-md table-fixed text-sm">
        <thead><tr className="text-xs text-outline"><th className="w-20 sm:w-24"><span className="sr-only">Outcome</span></th><th className="pb-2 font-normal">Not flagged</th><th className="pb-2 font-normal">Flagged</th></tr></thead>
        <tbody>
          <tr><th className="pr-2 text-left text-xs font-normal text-outline">Not retracted</th>{cell(matrix.tn, 'correct')}{cell(matrix.fp, 'false alarms')}</tr>
          <tr><th className="pr-2 text-left text-xs font-normal text-outline">Retracted</th>{cell(matrix.fn, 'missed')}{cell(matrix.tp, 'correct')}</tr>
        </tbody>
      </table>
    </Figure>
  )
}

/** SHAP summary: one dot per test paper; darker to lighter means a higher feature value. */
export function ShapSummary({ title, note, rows, unit }) {
  const { box, bubble, show, hide } = useTooltip()
  const [w, rowH] = [640, 34]
  const limit = Math.max(...rows.flatMap((r) => r.points.map(([v]) => Math.abs(v))), 1e-9)
  const x = (v) => w / 2 + (v / limit) * (w / 2 - 12)
  // Stable pseudo-random offsets, so dots do not jump between renders.
  const jitter = (i) => (((Math.sin(i * 12.9898) * 43758.5453) % 1 + 1) % 1 - 0.5) * (rowH - 14)
  const shade = (rank) => (rank == null ? QUIET : `hsl(238 ${35 + rank * 45}% ${30 + rank * 52}%)`)
  return (
    <Figure title={title} note={note}>
      <div ref={box} className="relative space-y-1" onMouseLeave={hide}>
        {rows.map((row) => (
          <div key={row.feature} className="items-center gap-3 sm:grid sm:grid-cols-[11.5rem_1fr]">
            <span className="text-sm leading-snug text-on-surface-variant">{row.label}</span>
            <svg viewBox={`0 0 ${w} ${rowH}`} className="h-auto w-full" role="img" aria-label={`${row.label}: SHAP contributions for ${row.points.length} papers`}
              onMouseMove={show(<><b>{row.label}</b><br />{row.points.length} papers, {num(Math.min(...row.points.map((p) => p[0])), 2)} to {num(Math.max(...row.points.map((p) => p[0])), 2)}</>)}>
              <line x1="0" x2={w} y1={rowH / 2} y2={rowH / 2} stroke={GRID} />
              <line x1={w / 2} x2={w / 2} y1="0" y2={rowH} stroke={AXIS} />
              {row.points.map(([v, rank], i) => <circle key={i} cx={x(v)} cy={rowH / 2 + jitter(i)} r="3.2" fill={shade(rank)} fillOpacity="0.85" />)}
            </svg>
          </div>
        ))}
        <div className="flex justify-between text-xs text-outline sm:pl-[12.25rem]"><span>Lowers the score</span><span>{unit}</span><span>Raises the score</span></div>
        <div className="flex items-center gap-2 pt-2 text-xs text-outline sm:pl-[12.25rem]">
          Low value <span className="h-2 w-24 rounded" style={{ background: 'linear-gradient(90deg,hsl(238 35% 30%),hsl(238 80% 82%))' }} /> High value
        </div>
        {bubble}
      </div>
    </Figure>
  )
}

export function DependenceChart({ row, unit }) {
  const { box, bubble, show, hide } = useTooltip()
  const [w, h] = [300, 180]
  const xs = row.points.map((p) => p[0])
  const ys = row.points.map((p) => p[1])
  const wide = Math.max(...xs) > 20
  const scale = (v) => (wide ? Math.sign(v) * Math.log1p(Math.abs(v)) : v)
  const [x0, x1] = [scale(Math.min(...xs)), scale(Math.max(...xs))]
  const yMax = Math.max(...ys.map(Math.abs), 1e-9)
  const px = (v) => 10 + ((scale(v) - x0) / (x1 - x0 || 1)) * (w - 20)
  const py = (v) => h / 2 - 8 - (v / yMax) * (h / 2 - 18)
  const show2 = (v) => (Math.abs(v) >= 20 ? Math.round(v).toLocaleString('en-GB') : Number(v.toFixed(3)))
  return (
    <Figure title={row.label}>
      <div ref={box} className="relative" onMouseLeave={hide}>
        <svg viewBox={`0 0 ${w} ${h}`} className="h-auto w-full" role="img" aria-label={`SHAP contribution against ${row.label}`}>
          <line x1="0" x2={w} y1={py(0)} y2={py(0)} stroke={AXIS} />
          {row.points.map(([a, b], i) => (
            <circle key={i} cx={px(a)} cy={py(b)} r="3" fill={ACCENT} fillOpacity="0.6" onMouseMove={show(<>{row.label}: {show2(a)}<br />Contribution {b > 0 ? '+' : ''}{num(b, 2)} {unit}</>)} />
          ))}
          <g fontSize="10" fill={TEXT}><text x="4" y={h - 4}>{show2(Math.min(...xs))}</text><text x={w - 4} y={h - 4} textAnchor="end">{show2(Math.max(...xs))}{wide ? ' (log scale)' : ''}</text><text x="4" y="10">+{num(yMax, 2)}</text></g>
        </svg>
        {bubble}
      </div>
    </Figure>
  )
}
