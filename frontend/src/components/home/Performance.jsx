import React from 'react'
import { ArrowRight } from 'lucide-react'
import { contribution, count, num, pct, range, shapUnit } from '../../lib/format'
import { ACCENT, BarList, QUIET } from '../charts/charts'
import { Button, ButtonLink, Card, Hint, Notice, Skeleton } from '../ui'

const METRICS = [
  ['roc_auc', 'ROC-AUC', 'The chance that a retracted paper scores above one that was not. Guessing gives 0.5.'],
  ['pr_auc', 'PR-AUC', 'Precision averaged over all levels of recall. Guessing gives the share of retracted papers, a quarter in this study.'],
  ['precision', 'Precision', 'Of the papers flagged at the cut-off, the share that were later retracted.'],
  ['recall', 'Recall', 'Of the papers later retracted, the share flagged at the cut-off.'],
  ['f1', 'F1-score', 'The harmonic mean of precision and recall at the cut-off.'],
  ['brier_score', 'Brier score', 'Average squared error of the calibrated output. Lower is better.'],
]

function Results({ m }) {
  const h = m.headline
  const { study, splits } = m.dataset
  const external = m.validation.find((v) => v.name === 'External sample')
  const models = m.model_comparison.filter((r) => r.kind !== 'baseline')
  const { importance, unit, n } = m.explainability
  const facts = [
    [count(study.papers), 'study papers'], [count(study.retracted), 'retracted'], [count(study.controls), 'not retracted'],
    [count(study.journals), 'journals'], [count(study.fields), 'academic fields'],
  ]
  return (
    <div className="space-y-6">
      <Card as="div" className="!p-0">
        <div className="border-b border-line px-5 py-4 sm:px-6">
          <h3 className="text-base font-semibold">Calibrated {m.selection.model}, held-out test</h3>
          <p className="prose-text mt-1">{count(h.n)} papers published in {splits.test.years}, {count(h.positives)} of them retracted. Ranges are 95% intervals.</p>
        </div>
        <dl className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
          {METRICS.map(([key, name, text]) => (
            <div key={key} className="px-5 py-5 sm:px-6">
              <dt className="flex items-center gap-1 text-xs text-outline">{name}<Hint label={name}>{text}</Hint></dt>
              <dd className="mt-1">
                <span className="block text-2xl font-semibold tabular-nums tracking-tight">{num(h[key])}</span>
                <span className="mt-1 block text-xs tabular-nums text-outline">{range(h.ci[key])}</span>
              </dd>
            </div>
          ))}
        </dl>
        {external && (
          <p className="border-t border-line px-5 py-4 text-sm leading-relaxed text-on-surface-variant sm:px-6">
            <span className="font-medium text-on-surface">External validation:</span> a separate sample of {count(external.n)} papers gave a ROC-AUC of {num(external.roc_auc)} and
            a PR-AUC of {num(external.pr_auc)}. Its papers were not matched, which makes it an easier task than the test above.
          </p>
        )}
      </Card>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card as="div">
          <BarList title="ROC-AUC by model" note="Same held-out test papers. Guessing scores 0.5. The model was chosen on development papers, not by this chart." format={(v) => num(v)} max={1}
            items={models.map((r) => ({ label: r.selected ? `${r.model} (selected)` : r.model, bars: [{ name: 'ROC-AUC', value: r.roc_auc, color: r.selected ? ACCENT : QUIET, rows: [['95% interval', range(r.ci.roc_auc)], ['PR-AUC', num(r.pr_auc)]] }] }))} />
        </Card>
        <Card as="div">
          <BarList title="Most influential signals" note={`Average effect on the score over ${count(n)} test papers, in ${shapUnit(unit)}. This describes the model, not causes.`} format={(v) => contribution(v, unit).replace('+', '')}
            items={importance.slice(0, 6).map((f) => ({ label: f.label, bars: [{ name: 'Average effect', value: f.mean_abs_shap, rows: [['Share of all effects', pct(f.importance)]] }] }))} />
        </Card>
      </div>
      <dl className="flex flex-wrap gap-x-10 gap-y-4">
        {facts.map(([value, label]) => (
          <div key={label} className="flex flex-col-reverse"><dt className="text-sm text-outline">{label}</dt><dd className="text-xl font-semibold tabular-nums">{value}</dd></div>
        ))}
      </dl>
      <div className="flex flex-col items-start justify-between gap-5 sm:flex-row sm:items-center">
        <p className="prose-text">Performance reflects the study’s matched dataset and does not directly represent real-world retraction probabilities.</p>
        <ButtonLink href="#analytics" variant="secondary" className="shrink-0">Explore Full Model Analytics<ArrowRight className="h-4 w-4" aria-hidden="true" /></ButtonLink>
      </div>
    </div>
  )
}

/** Evaluation results from the metrics API. Nothing is shown in their place when they are missing. */
export default function Performance({ metrics, onRetry }) {
  if (metrics.state === 'ready') return <Results m={metrics.data} />
  if (metrics.state === 'error') {
    return (
      <Notice tone="error" title="The evaluation results are unavailable" action={<Button variant="secondary" onClick={onRetry}>Try again</Button>}>
        <p>{metrics.message}</p>
      </Notice>
    )
  }
  return (
    <div aria-busy="true">
      <p role="status" className="sr-only">Loading the evaluation results</p>
      <Skeleton className="h-52 w-full !rounded-xl" />
      <div className="mt-6 grid gap-6 lg:grid-cols-2"><Skeleton className="h-80 !rounded-xl" /><Skeleton className="h-80 !rounded-xl" /></div>
    </div>
  )
}
