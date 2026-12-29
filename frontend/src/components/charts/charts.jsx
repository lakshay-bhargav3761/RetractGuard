import React, { useEffect, useId, useMemo, useRef, useState } from 'react'
import { contribution, count, num, pct, range, shapUnit } from '../../lib/format'
import { DataTable } from '../ui'

const AXIS = '#5c6274'
const GRID = '#1f2633'
const TEXT = '#a9a7b8'
const CARD = '#111620'
export const ACCENT = '#7c80f2'
export const WARM = '#d9784a'
export const COOL = '#3f93d6'
export const QUIET = '#5a5f73'
export const LEVEL_COLORS = { Low: '#26a98c', Moderate: '#bd9029', High: '#d64f66' }

/** Drawn width of an element, so that chart text keeps its size on small screens. */
function useWidth(ref, fallback) {
  const [width, setWidth] = useState(fallback)
  useEffect(() => {
    if (typeof ResizeObserver === 'undefined' || !ref.current) return undefined
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(260, Math.round(entry.contentRect.width))))
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [ref])
  return width
}

/** Tooltip that follows the pointer, and sits above the element when it has keyboard focus. */
function useTooltip() {
  const box = useRef(null)
  const [tip, setTip] = useState(null)
  const place = (content, clientX, clientY) => {
    const area = box.current.getBoundingClientRect()
    setTip({ content, x: Math.min(Math.max(clientX - area.left, 116), Math.max(area.width - 116, 116)), y: clientY - area.top })
  }
  const show = (content) => (event) => {
    const target = event.currentTarget.getBoundingClientRect()
    const pointer = event.type.startsWith('mouse')
    place(content, pointer ? event.clientX : target.left + target.width / 2, pointer ? event.clientY : target.top + 8)
  }
  const hide = () => setTip(null)
  const bubble = tip && (
    <div role="tooltip" style={{ left: tip.x, top: tip.y - 14 }}
      className="pointer-events-none absolute z-20 w-max max-w-[232px] -translate-x-1/2 -translate-y-full rounded-lg border border-outline-variant bg-surface-container-high px-3 py-2 text-xs leading-relaxed text-on-surface shadow-lg">
      {tip.content}
    </div>
  )
  return { box, bubble, show, place, hide, bind: (content) => ({ onMouseMove: show(content), onMouseLeave: hide, onFocus: show(content), onBlur: hide }) }
}

const Tip = ({ title, rows = [], children }) => (
  <>
    <span className="block font-semibold">{title}</span>
    {rows.map(([name, value]) => (
      <span key={name} className="flex justify-between gap-5"><span className="text-on-surface-variant">{name}</span><span className="tabular-nums">{value}</span></span>
    ))}
    {children && <span className="mt-1 block text-on-surface-variant">{children}</span>}
  </>
)

/** Title, legend, chart, and the same numbers as a table for anyone who cannot use the chart. */
export function Figure({ title, note, legend, table, children, action }) {
  const [asTable, setAsTable] = useState(false)
  return (
    <figure className="min-w-0">
      <figcaption className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className={`min-w-0 flex-1 ${action ? 'max-sm:basis-full' : ''}`}>
          <p className="text-base font-semibold text-on-surface">{title}</p>
          {note && <p className="prose-text mt-1">{note}</p>}
        </div>
        {action}
        {table && (
          <button type="button" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}
            className="-mr-2 min-h-9 shrink-0 rounded-md px-2 text-xs font-medium text-outline transition-colors hover:bg-surface-container hover:text-on-surface">
            {asTable ? 'Show chart' : 'Show table'}<span className="sr-only"> for {title}</span>
          </button>
        )}
      </figcaption>
      {legend && !asTable && (
        <ul className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-on-surface-variant">
          {legend.map((item) => (
            <li key={item.label} className="flex items-center gap-2">
              <svg width="16" height="8" aria-hidden="true">
                <line x1="0" y1="4" x2="16" y2="4" stroke={item.color} strokeWidth={item.thin ? 1.5 : 4} strokeDasharray={item.dash} />
              </svg>
              {item.label}
            </li>
          ))}
        </ul>
      )}
      <div className="mt-4">{asTable ? <DataTable caption={title} {...table} /> : children}</div>
    </figure>
  )
}

const P = { l: 42, r: 10, t: 10, b: 40, w: 380, h: 300 }
const sx = (v) => P.l + v * (P.w - P.l - P.r)
const sy = (v) => P.h - P.b - v * (P.h - P.t - P.b)
/** Pointer position in 0-1 chart units. */
function chartPoint(event) {
  const area = event.currentTarget.getBoundingClientRect()
  const x = ((event.clientX - area.left) / area.width) * P.w
  const y = ((event.clientY - area.top) / area.height) * P.h
  return [(x - P.l) / (P.w - P.l - P.r), (P.h - P.b - y) / (P.h - P.t - P.b)]
}
const toClient = (event, a, b) => {
  const area = event.currentTarget.getBoundingClientRect()
  return [area.left + (sx(a) / P.w) * area.width, area.top + (sy(b) / P.h) * area.height]
}

function UnitAxes({ x, y }) {
  return (
    <g fontSize="11" fill={TEXT}>
      {[0, 0.25, 0.5, 0.75, 1].map((v) => (
        <g key={v}>
          <line x1={sx(0)} x2={sx(1)} y1={sy(v)} y2={sy(v)} stroke={GRID} />
          <text x={P.l - 8} y={sy(v) + 4} textAnchor="end">{v}</text>
          <text x={sx(v)} y={P.h - P.b + 17} textAnchor="middle">{v}</text>
        </g>
      ))}
      <line x1={sx(0)} x2={sx(1)} y1={sy(0)} y2={sy(0)} stroke={AXIS} />
      <text x={sx(0.5)} y={P.h - 4} textAnchor="middle">{x}</text>
      <text transform={`translate(10 ${sy(0.5)}) rotate(-90)`} textAnchor="middle">{y}</text>
    </g>
  )
}

/** ROC or precision-recall curve. Hovering reads off the focus model; the ring marks the chosen cut-off. */
export function CurveChart({ title, note, rows, curve, focus, xLabel, yLabel, metric, reference, marker }) {
  const { box, bubble, place, hide } = useTooltip()
  const [dot, setDot] = useState(null)
  const path = (points) => points.map(([a, b], i) => `${i ? 'L' : 'M'}${sx(a).toFixed(1)} ${sy(b).toFixed(1)}`).join('')
  const row = rows.find((r) => r.model === focus)
  const points = row.curves[curve]
  const leave = () => { hide(); setDot(null) }
  const move = (event) => {
    const [x, y] = chartPoint(event)
    if (x < -0.05 || x > 1.05 || y < -0.05) return leave()
    const near = points.reduce((best, p) => ((p[0] - x) ** 2 + (p[1] - y) ** 2 < (best[0] - x) ** 2 + (best[1] - y) ** 2 ? p : best))
    setDot(near)
    return place(<Tip title={focus} rows={[[xLabel, pct(near[0], 1)], [yLabel, pct(near[1], 1)], ['Cut-off', near[2] == null ? 'nothing flagged' : num(near[2], 3)]]} />, ...toClient(event, near[0], near[1]))
  }
  const step = Math.max(1, Math.ceil(points.length / 14))
  return (
    <Figure title={title} note={note}
      table={{ head: ['Cut-off', xLabel, yLabel], rows: points.filter((_, i) => i % step === 0 && points[i][2] != null).map((p) => [num(p[2], 3), pct(p[0], 1), pct(p[1], 1)]) }}
      legend={[{ label: `${focus} (${metric.label} ${num(row[metric.key])})`, color: ACCENT }, { label: 'Other models', color: QUIET, thin: true }, { label: reference.label, color: TEXT, thin: true, dash: '2 4' }]}>
      <div ref={box} className="relative">
        <svg viewBox={`0 0 ${P.w} ${P.h}`} className="h-auto w-full cursor-crosshair" role="img" onMouseMove={move} onMouseLeave={leave}
          aria-label={`${title}. ${focus}: ${metric.label} ${num(row[metric.key])}. Use Show table for the values.`}>
          <UnitAxes x={xLabel} y={yLabel} />
          <line x1={sx(0)} y1={sy(reference.from)} x2={sx(1)} y2={sy(reference.to)} stroke={TEXT} strokeDasharray="2 4" />
          {rows.filter((r) => r.model !== focus && r.kind !== 'baseline').map((r) => <path key={r.model} d={path(r.curves[curve])} fill="none" stroke={QUIET} strokeOpacity="0.6" strokeWidth="1.2" />)}
          <path d={path(points)} fill="none" stroke={ACCENT} strokeWidth="2.5" strokeLinejoin="round" />
          {marker && <circle data-testid={`marker-${curve}`} cx={sx(marker[0])} cy={sy(marker[1])} r="6" fill={CARD} stroke="#dfe2f1" strokeWidth="2.5" />}
          {dot && <g pointerEvents="none"><line x1={sx(dot[0])} x2={sx(dot[0])} y1={sy(0)} y2={sy(dot[1])} stroke={AXIS} /><circle cx={sx(dot[0])} cy={sy(dot[1])} r="4.5" fill={ACCENT} stroke={CARD} strokeWidth="2" /></g>}
        </svg>
        {bubble}
      </div>
    </Figure>
  )
}

export function CalibrationChart({ title, note, series }) {
  const { box, bubble, bind } = useTooltip()
  const colors = series.length > 1 ? [QUIET, ACCENT] : [ACCENT]
  const main = series.length - 1
  return (
    <Figure title={title} note={note}
      table={{ head: ['Predicted', 'Observed', '95% interval', 'Papers'], rows: series[main].points.map((p) => [pct(p.predicted, 1), pct(p.observed, 1), `${pct(p.ci[0])} to ${pct(p.ci[1])}`, p.n]) }}
      legend={[...series.map((s, i) => ({ label: s.name, color: colors[i], thin: i !== main })), { label: 'Perfect calibration', color: TEXT, thin: true, dash: '2 4' }]}>
      <div ref={box} className="relative">
        <svg viewBox={`0 0 ${P.w} ${P.h}`} className="h-auto w-full" role="img" aria-label={`${title}. Use Show table for the values.`}>
          <UnitAxes x="Predicted" y="Observed" />
          <line x1={sx(0)} y1={sy(0)} x2={sx(1)} y2={sy(1)} stroke={TEXT} strokeDasharray="2 4" />
          {series.map((s, i) => (
            <g key={s.name}>
              {i === main && s.points.map((p) => <line key={p.predicted} x1={sx(p.predicted)} x2={sx(p.predicted)} y1={sy(p.ci[0])} y2={sy(p.ci[1])} stroke={colors[i]} strokeOpacity="0.4" strokeWidth="2" />)}
              <polyline fill="none" stroke={colors[i]} strokeWidth={i === main ? 2 : 1.3} points={s.points.map((p) => `${sx(p.predicted)},${sy(p.observed)}`).join(' ')} />
              {s.points.map((p) => (
                <g key={p.predicted} {...bind(<Tip title={s.name} rows={[['Predicted', pct(p.predicted, 1)], ['Observed', pct(p.observed, 1)], ['95% interval', `${pct(p.ci[0])} to ${pct(p.ci[1])}`], ['Papers', p.n]]} />)}>
                  <circle cx={sx(p.predicted)} cy={sy(p.observed)} r="4.5" fill={colors[i]} stroke={CARD} strokeWidth="2" />
                  <circle cx={sx(p.predicted)} cy={sy(p.observed)} r="12" fill="transparent" />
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
export function BarList({ title, note, items, format, max, legend, head, wide = false }) {
  const { box, bubble, bind } = useTooltip()
  const top = max ?? Math.max(...items.flatMap((i) => i.bars.map((b) => b.value)), 1e-9)
  const names = items[0].bars.map((b) => b.name)
  return (
    <Figure title={title} note={note} legend={legend}
      table={{ head: head || ['', ...names.map((n) => n || 'Value')], rows: items.map((i) => [i.label, ...i.bars.map((b) => format(b.value))]) }}>
      <div ref={box} className="relative">
        <ul className="space-y-1">
          {items.map((item) => (
            <li key={item.label} className={`-mx-2 grid items-center gap-3 rounded-md px-2 py-1 text-sm transition-colors hover:bg-surface-container ${wide ? 'grid-cols-[minmax(0,9rem)_1fr] sm:grid-cols-[13rem_1fr]' : 'grid-cols-[minmax(0,9rem)_1fr]'}`}>
              <span className="leading-snug text-on-surface-variant">{item.label}</span>
              <span className="space-y-0.5">
                {item.bars.map((bar) => (
                  <span key={bar.name || 'v'} className="flex items-center gap-2" {...bind(<Tip title={item.label} rows={[[bar.name || 'Value', format(bar.value)], ...(bar.rows || [])]}>{item.detail}</Tip>)}>
                    <span className="h-2.5 min-w-0.5 rounded-r transition-[width] duration-500" style={{ width: `calc((100% - 3.5rem) * ${Math.max(0, bar.value) / top})`, background: bar.color || ACCENT }} />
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

const VIEWS = {
  ranking: { label: 'Ranking', columns: [['roc_auc', 'ROC-AUC', () => 0.5], ['pr_auc', 'PR-AUC', (r) => r.prevalence]] },
  cutoff: { label: 'At the cut-off', columns: [['precision', 'Precision', (r) => r.prevalence], ['recall', 'Recall'], ['f1', 'F1']] },
  other: { label: 'Error and CV', columns: [['brier_score', 'Brier (lower is better)'], ['cv_pr_auc', 'PR-AUC, cross-validated', (r) => r.prevalence]] },
}

/** One row per model and one column per metric. Choosing a row shows that model everywhere on the page. */
export function ModelComparison({ rows, focus, onFocus, note }) {
  const { box, bubble, bind } = useTooltip()
  const [view, setView] = useState('ranking')
  const { columns } = VIEWS[view]
  const all = Object.values(VIEWS).flatMap((v) => v.columns)
  const switcher = (
    <div role="group" aria-label="Metrics to compare" className="flex rounded-lg border border-line bg-surface p-0.5">
      {Object.entries(VIEWS).map(([id, v]) => (
        <button key={id} type="button" aria-pressed={view === id} onClick={() => setView(id)}
          className={`min-h-9 rounded-md px-2.5 text-xs font-medium transition-colors ${view === id ? 'bg-surface-container-high text-on-surface' : 'text-outline hover:text-on-surface'}`}>{v.label}</button>
      ))}
    </div>
  )
  return (
    <Figure title="Model comparison" note={note} action={switcher}
      table={{ head: ['Model', ...all.map((c) => c[1])], rows: rows.map((r) => [`${r.model}${r.selected ? ' (selected)' : r.kind === 'baseline' ? ' (baseline)' : ''}`, ...all.map(([key]) => num(r[key]))]) }}>
      <div ref={box} className="relative">
        <div aria-hidden="true" className={`hidden gap-6 px-3 pb-2 text-xs text-outline sm:grid ${columns.length === 3 ? 'sm:grid-cols-[12rem_1fr_1fr_1fr]' : 'sm:grid-cols-[14rem_1fr_1fr]'}`}>
          <span>Model</span>{columns.map((c) => <span key={c[0]}>{c[1]}</span>)}
        </div>
        <ul className="space-y-1">
          {rows.map((r) => (
            <li key={r.model}>
              <button type="button" aria-pressed={r.model === focus} onClick={() => onFocus(r.model)}
                className={`grid w-full gap-x-6 gap-y-1.5 rounded-lg border px-3 py-2.5 text-left text-sm transition-colors sm:min-h-11 sm:items-center ${columns.length === 3 ? 'sm:grid-cols-[12rem_1fr_1fr_1fr]' : 'sm:grid-cols-[14rem_1fr_1fr]'} ${
                  r.model === focus ? 'border-primary/50 bg-surface-container' : 'border-transparent hover:bg-surface-container-low'}`}>
                <span className="flex flex-wrap items-center gap-x-2">
                  <span className={r.selected ? 'font-semibold' : 'text-on-surface-variant'}>{r.model}</span>{' '}
                  {r.selected && <span className="rounded bg-primary/15 px-1.5 py-0.5 text-xs text-primary">selected</span>}
                  {r.kind === 'baseline' && <span className="text-xs text-outline">baseline</span>}
                </span>
                {columns.map(([key, label, guess]) => (
                  <span key={key} className="flex items-center gap-3" {...bind(<Tip title={r.model} rows={[[label, num(r[key])], ...(r.ci?.[key] ? [['95% interval', range(r.ci[key])]] : []), ...(guess ? [['Guessing', num(guess(r), 2)]] : [])]} />)}>
                    <span className="w-24 shrink-0 text-xs text-outline sm:hidden">{label}</span>
                    <span className="relative h-2 flex-1 rounded bg-surface-container-highest/50">
                      <span className="absolute inset-y-0 left-0 rounded transition-[width] duration-500" style={{ width: pct(r[key], 2), background: r.kind === 'baseline' ? QUIET : ACCENT, opacity: r.selected || r.kind === 'baseline' ? 1 : 0.6 }} />
                      {guess && <span className="absolute -inset-y-0.5 w-px bg-on-surface-variant" style={{ left: pct(guess(r), 2) }} />}
                    </span>
                    <span className="w-11 text-right tabular-nums">{num(r[key])}</span>
                  </span>
                ))}
              </button>
            </li>
          ))}
        </ul>
        {columns.some((c) => c[2]) && <p className="mt-3 flex items-center gap-2 px-3 text-xs text-outline"><span className="h-3 w-px bg-on-surface-variant" aria-hidden="true" />What guessing would score</p>}
        {bubble}
      </div>
    </Figure>
  )
}

/** Point estimate with its 95% interval, one row per evaluation. */
export function IntervalList({ title, note, rows, metric = 'roc_auc', reference }) {
  const { box, bubble, bind } = useTooltip()
  return (
    <Figure title={title} note={note} legend={[{ label: 'Estimate and 95% interval', color: ACCENT }, { label: reference.label, color: TEXT, thin: true }]}
      table={{ head: ['Evaluation', 'Estimate', '95% interval', 'Papers', 'Retracted'], rows: rows.map((r) => [r.name, num(r.value), range(r.ci), count(r.n), r.positives]) }}>
      <div ref={box} className="relative">
        <ul>
          {rows.map((row) => (
            <li key={row.name} className="-mx-2 rounded-md px-2 py-2 transition-colors hover:bg-surface-container"
              {...bind(<Tip title={row.name} rows={[[metric === 'roc_auc' ? 'ROC-AUC' : 'PR-AUC', num(row.value)], ['95% interval', range(row.ci)], ['Papers', count(row.n)], ['Retracted', row.positives]]}>{row.detail}</Tip>)}>
              <div className="flex justify-between gap-3 text-sm">
                <span className="text-on-surface-variant">{row.name}{row.tag && <span className="ml-2 text-xs text-outline">{row.tag}</span>}</span>
                <span className="shrink-0 font-medium tabular-nums">{num(row.value)}</span>
              </div>
              <div className="relative mt-1.5 h-3">
                <span className="absolute inset-x-0 top-1/2 h-px bg-surface-container-highest" />
                <span className="absolute top-1/2 h-1 -translate-y-1/2 rounded" style={{ left: pct(row.ci[0], 2), width: pct(row.ci[1] - row.ci[0], 2), background: ACCENT, opacity: 0.5 }} />
                <span className="absolute top-0 h-3 w-px" style={{ left: pct(reference.value(row), 2), background: TEXT }} />
                <span className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full" style={{ left: pct(row.value, 2), background: ACCENT, boxShadow: `0 0 0 2px ${CARD}` }} />
              </div>
            </li>
          ))}
        </ul>
        <div aria-hidden="true" className="mt-1 flex justify-between text-xs text-outline"><span>0</span><span>0.5</span><span>1</span></div>
        {bubble}
      </div>
    </Figure>
  )
}

export function ConfusionMatrix({ matrix, title, note }) {
  const { box, bubble, bind } = useTooltip()
  const retracted = matrix.tp + matrix.fn
  const sound = matrix.tn + matrix.fp
  const cell = (key, name, plain, rowTotal, meaning) => {
    const value = matrix[key]
    return (
      <td tabIndex={0} className="w-1/2 rounded-lg px-2 py-5 text-center transition-shadow hover:shadow-[inset_0_0_0_1px_#7c80f2]" style={{ background: `rgba(124,128,242,${0.06 + 0.34 * (value / rowTotal)})` }}
        {...bind(<Tip title={name} rows={[['Papers', count(value)], ['Share of this row', pct(value / rowTotal, 1)]]}>{meaning}</Tip>)}>
        <span className="block text-2xl font-semibold tabular-nums text-on-surface">{value}</span>
        <span className="text-xs text-on-surface-variant">{plain}</span>
      </td>
    )
  }
  const head = 'pb-1 text-xs font-normal text-outline'
  return (
    <Figure title={title} note={note}>
      <div ref={box} className="relative">
        <table className="w-full table-fixed border-separate border-spacing-1 text-sm">
          <thead><tr><td className="w-20 sm:w-24" /><th scope="col" className={head}>Not flagged</th><th scope="col" className={head}>Flagged</th></tr></thead>
          <tbody>
            <tr><th scope="row" className="pr-2 text-left text-xs font-normal text-outline">Not retracted<br />({sound})</th>
              {cell('tn', 'True negatives', 'correctly passed', sound, 'Not retracted, and not flagged.')}{cell('fp', 'False positives', 'false alarms', sound, 'Flagged, although not retracted in the window.')}</tr>
            <tr><th scope="row" className="pr-2 text-left text-xs font-normal text-outline">Retracted<br />({retracted})</th>
              {cell('fn', 'False negatives', 'missed', retracted, 'Later retracted, but not flagged.')}{cell('tp', 'True positives', 'correctly flagged', retracted, 'Flagged, and later retracted.')}</tr>
          </tbody>
        </table>
        {bubble}
      </div>
    </Figure>
  )
}

/** Where test papers fall on the score, by class, with the category boundaries. */
export function ScoreHistogram({ title, note, bands, limits }) {
  const { box, bubble, bind } = useTooltip()
  const w = useWidth(box, 960)
  const [h, l, b, t] = [270, 36, 42, 26]
  const top = Math.ceil(Math.max(...bands.map((d) => d.retracted + d.not_retracted)) / 20) * 20
  const last = bands[bands.length - 1].to
  const x = (v) => l + (v / last) * (w - l - 4)
  const y = (v) => h - b - (v / top) * (h - b - t)
  return (
    <Figure title={title} note={note} legend={[{ label: 'Not retracted', color: COOL }, { label: 'Retracted', color: WARM }]}
      table={{ head: ['Score', 'Not retracted', 'Retracted'], rows: bands.map((d) => [`${d.from} to ${d.to}`, d.not_retracted, d.retracted]) }}>
      <div ref={box} className="relative">
        <svg viewBox={`0 0 ${w} ${h}`} className="h-auto w-full" role="img" aria-label={`${title}. Use Show table for the values.`}>
          <g fontSize="12" fill={TEXT}>
            {[0, 0.5, 1].map((s) => <g key={s}><line x1={l} x2={w} y1={y(s * top)} y2={y(s * top)} stroke={s ? GRID : AXIS} /><text x={l - 6} y={y(s * top) + 4} textAnchor="end">{s * top}</text></g>)}
            {bands.filter((d) => d.from % 10 === 0).map((d) => <text key={d.from} x={x(d.from)} y={h - b + 17} textAnchor="middle">{d.from}</text>)}
            <text x={(l + w) / 2} y={h - 4} textAnchor="middle">Score</text>
            {[['Moderate', limits.moderate_min, -6, 'end'], ['High', limits.high_min, 6, 'start']].map(([name, at, shift, anchor]) => <g key={name}><line x1={x(at)} x2={x(at)} y1={t - 14} y2={h - b} stroke={TEXT} strokeDasharray="3 3" /><text x={x(at) + shift} y={t - 5} textAnchor={anchor}>{name} from {at}</text></g>)}
          </g>
          {bands.map((d) => {
            const width = x(d.to) - x(d.from) - 3
            const total = d.retracted + d.not_retracted
            return (
              <g key={d.from} className="group" {...bind(<Tip title={`Score ${d.from} to ${d.to}`} rows={[['Papers', total], ['Retracted', `${d.retracted}${total ? ` (${pct(d.retracted / total)})` : ''}`]]} />)}>
                <rect x={x(d.from)} y={t} width={width + 3} height={h - b - t} fill="transparent" />
                <rect x={x(d.from) + 1.5} y={y(d.not_retracted)} width={width} height={y(0) - y(d.not_retracted)} fill={COOL} className="transition-opacity group-hover:opacity-80" />
                {d.retracted > 0 && <rect x={x(d.from) + 1.5} y={y(total)} width={width} height={Math.max(1, y(d.not_retracted) - y(total) - 1.5)} rx="1.5" fill={WARM} className="transition-opacity group-hover:opacity-80" />}
              </g>
            )
          })}
        </svg>
        {bubble}
      </div>
    </Figure>
  )
}

// Stable pseudo-random offsets, so dots do not jump between renders.
const jitter = (i, height) => (((Math.sin(i * 12.9898) * 43758.5453) % 1 + 1) % 1 - 0.5) * height
const shade = (rank) => (rank == null ? QUIET : `hsl(238 ${35 + rank * 45}% ${32 + rank * 50}%)`)

/** One row of dots per signal; lighter dots have higher values. Hovering reads the nearest paper. */
export function ShapSummary({ title, note, rows, unit, describe }) {
  const { box, bubble, place, hide } = useTooltip()
  const [w, rowH] = [640, 36]
  const limit = useMemo(() => Math.max(...rows.flatMap((r) => r.points.map(([v]) => Math.abs(v))), 1e-9), [rows])
  const x = (v) => w / 2 + (v / limit) * (w / 2 - 12)
  const dots = useMemo(() => Object.fromEntries(rows.map((row) => [row.feature, row.points.map(([v, rank], i) => <circle key={i} cx={x(v)} cy={rowH / 2 + jitter(i, rowH - 14)} r="3.2" fill={shade(rank)} fillOpacity="0.85" />)])), [rows, limit]) // eslint-disable-line react-hooks/exhaustive-deps
  const move = (row) => (event) => {
    const area = event.currentTarget.getBoundingClientRect()
    const at = ((event.clientX - area.left) / area.width) * w
    const [v, rank] = row.points.reduce((a, p) => (Math.abs(x(p[0]) - at) < Math.abs(x(a[0]) - at) ? p : a))
    place(<Tip title={row.label} rows={[['Contribution', `${contribution(v, unit)} ${shapUnit(unit)}`], ['Value', rank == null ? 'unavailable' : `higher than ${pct(rank)} of papers`]]}>{describe[row.feature]}</Tip>, event.clientX, event.clientY)
  }
  return (
    <Figure title={title} note={note}
      table={{ head: ['Signal', 'Lowest', 'Median', 'Highest'], rows: rows.map((r) => { const s = r.points.map((p) => p[0]).sort((a, b) => a - b); return [r.label, ...[s[0], s[Math.floor(s.length / 2)], s[s.length - 1]].map((v) => contribution(v, unit))] }) }}>
      <div ref={box} className="relative space-y-1">
        {rows.map((row) => (
          <div key={row.feature} className="items-center gap-3 rounded-md transition-colors hover:bg-surface-container sm:grid sm:grid-cols-[13rem_1fr]">
            <span className="text-sm leading-snug text-on-surface-variant">{row.label}</span>
            <svg viewBox={`0 0 ${w} ${rowH}`} className="h-auto w-full" role="img" aria-label={`${row.label}: contributions for ${row.points.length} papers`} onMouseMove={move(row)} onMouseLeave={hide}>
              <line x1="0" x2={w} y1={rowH / 2} y2={rowH / 2} stroke={GRID} /><line x1={w / 2} x2={w / 2} y1="0" y2={rowH} stroke={AXIS} />
              {dots[row.feature]}
            </svg>
          </div>
        ))}
        <div className="flex justify-between text-xs text-outline sm:pl-[13.75rem]"><span>Lowers the score</span><span>Raises the score</span></div>
        <div className="flex items-center gap-2 pt-2 text-xs text-outline sm:pl-[13.75rem]">
          Low value <span className="h-2 w-24 rounded" style={{ background: 'linear-gradient(90deg,hsl(238 35% 32%),hsl(238 80% 82%))' }} /> High value
        </div>
        {bubble}
      </div>
    </Figure>
  )
}

export function DependenceChart({ row, unit, description }) {
  const { box, bubble, bind } = useTooltip()
  const [w, h] = [300, 180]
  const xs = row.points.map((p) => p[0])
  const wide = Math.max(...xs) > 20
  const scale = (v) => (wide ? Math.sign(v) * Math.log1p(Math.abs(v)) : v)
  const [x0, x1] = [scale(Math.min(...xs)), scale(Math.max(...xs))]
  const yMax = Math.max(...row.points.map((p) => Math.abs(p[1])), 1e-9)
  const px = (v) => 10 + ((scale(v) - x0) / (x1 - x0 || 1)) * (w - 20)
  const py = (v) => h / 2 - 8 - (v / yMax) * (h / 2 - 22)
  const shown = (v) => (Math.abs(v) >= 20 ? Math.round(v).toLocaleString('en-GB') : Number(v.toFixed(3)))
  return (
    <div>
      <p className="text-sm font-medium">{row.label}</p>
      <p className="mt-0.5 text-sm text-outline">{description}</p>
      <div ref={box} className="relative mt-3">
        <svg viewBox={`0 0 ${w} ${h}`} className="h-auto w-full" role="img" aria-label={`Contribution against ${row.label}`}>
          <line x1="0" x2={w} y1={py(0)} y2={py(0)} stroke={AXIS} />
          {row.points.map(([a, b], i) => <circle key={i} cx={px(a)} cy={py(b)} r="3" fill={ACCENT} fillOpacity="0.6" {...bind(<Tip title={row.label} rows={[['Value', shown(a)], ['Contribution', `${contribution(b, unit)} ${shapUnit(unit)}`]]} />)} />)}
          <g fontSize="10" fill={TEXT}><text x="4" y={h - 4}>{shown(Math.min(...xs))}</text><text x={w - 4} y={h - 4} textAnchor="end">{shown(Math.max(...xs))}{wide ? ' (log scale)' : ''}</text><text x="4" y="10">{contribution(yMax, unit)} {shapUnit(unit)}</text></g>
        </svg>
        {bubble}
      </div>
    </div>
  )
}

/** Signed bars around zero for one paper. */
export function ContributionChart({ factors, unit }) {
  const { box, bubble, bind } = useTooltip()
  const largest = Math.max(...factors.map((f) => f.abs_contribution), 1e-9)
  return (
    <div ref={box} className="relative">
      <ul className="divide-y divide-line">
        {factors.map((f) => {
          const flat = f.contribution === 0
          const raised = f.contribution > 0
          const missing = f.availability_status === 'unavailable'
          const word = flat ? 'No effect on the score' : raised ? 'Raised the score' : 'Lowered the score'
          return (
            <li key={f.feature} tabIndex={0} className="grid gap-x-6 gap-y-2.5 rounded-md px-2 py-3.5 transition-colors hover:bg-surface-container-low sm:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] sm:items-center"
              {...bind(<Tip title={f.label} rows={[[missing ? 'Original value' : 'Value', f.formatted_value ?? 'n/a'], ...(missing && f.formatted_imputed_value ? [['Filled in by the model', f.formatted_imputed_value]] : []), ['Direction', word], ['Contribution', `${contribution(f.contribution, unit)} ${shapUnit(unit)}`], ...(f.relative_share_pct != null ? [['Share of all effects', `${Math.round(f.relative_share_pct)}%`]] : [])]}>{f.description}</Tip>)}>
              <div className="min-w-0">
                <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm sm:justify-start">
                  <span className="font-medium">{f.label}</span>
                  <span className={missing ? 'text-outline' : 'tabular-nums text-on-surface-variant'}>{f.formatted_value}</span>
                </p>
                <p className="mt-0.5 text-sm leading-relaxed text-outline">{missing ? `Not observed. The model used ${f.formatted_imputed_value ?? 'a typical value'}, the training median, so this bar does not describe the paper.` : f.description}</p>
              </div>
              <div className="flex items-center gap-3">
                <span className="relative h-3 flex-1" aria-hidden="true">
                  <span className="absolute left-1/2 top-[-6px] h-6 w-px bg-outline-variant" />
                  <span style={{ width: `${(50 * f.abs_contribution) / largest}%`, [raised ? 'left' : 'right']: '50%' }} className={`absolute h-full transition-[width] duration-500 ${raised ? 'rounded-r bg-raised' : 'rounded-l bg-lowered'} ${missing ? 'opacity-50' : ''}`} />
                </span>
                <span className="w-14 text-right text-sm font-medium tabular-nums"><span className="sr-only">{word}: </span>{contribution(f.contribution, unit)}</span>
              </div>
            </li>
          )
        })}
      </ul>
      {bubble}
    </div>
  )
}

/** A 270 degree dial. The track shows the three categories; the bright arc runs up to the score.
    Without a level the score is exploratory, and no categories are drawn. */
export function RiskGauge({ score, level, limits }) {
  const id = useId()
  const [size, r, stroke] = [220, 88, 13]
  const full = 1.5 * Math.PI * r
  const point = (v, radius) => {
    const angle = ((135 + 2.7 * v) * Math.PI) / 180
    return [size / 2 + radius * Math.cos(angle), size / 2 + radius * Math.sin(angle)]
  }
  const arc = (from, to, radius = r) => {
    const [a, b] = [point(from, radius), point(to, radius)]
    return `M${a[0]} ${a[1]}A${radius} ${radius} 0 ${(to - from) * 2.7 > 180 ? 1 : 0} 1 ${b[0]} ${b[1]}`
  }
  const bands = !level ? [] : [['Low', 0, limits.moderate_min], ['Moderate', limits.moderate_min, limits.high_min], ['High', limits.high_min, 100]]
  const length = (score / 100) * full
  return (
    <div className="relative mx-auto w-full max-w-[220px]" role="img" aria-labelledby={id}>
      <span id={id} className="sr-only">{`Score ${score} on a scale from 0 to 100. ${level ? `Category: ${level}` : 'Exploratory, no category'}.`}</span>
      <svg viewBox={`0 0 ${size} 196`} aria-hidden="true" className="h-auto w-full">
        <path d={arc(0, 100)} fill="none" stroke="#1f2633" strokeWidth={stroke} />
        {score > 0 && <path key={score} d={arc(0, Math.max(score, 0.5))} fill="none" stroke={LEVEL_COLORS[level] || '#8d98a9'} strokeWidth={stroke} strokeDasharray={`${length} ${full}`} className="gauge-arc" style={{ '--gauge-length': length }} />}
        {bands.map(([name, from, to]) => <path key={name} d={arc(from + 0.5, to - 0.5, r + 13)} fill="none" stroke={LEVEL_COLORS[name]} strokeOpacity={name === level ? 1 : 0.35} strokeWidth="3" />)}
      </svg>
      <div aria-hidden="true" className="absolute inset-x-0 top-[38%] text-center">
        <p className="text-5xl font-semibold tabular-nums tracking-tight">{num(score, 1)}</p>
        <p className="mt-0.5 text-sm text-outline">out of 100</p>
      </div>
    </div>
  )
}
