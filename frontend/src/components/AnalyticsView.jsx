import React, { useState } from 'react'
import { count, longDate, num, pct, range } from '../lib/format'
import {
  ACCENT, BarList, CalibrationChart, ConfusionMatrix, COOL, CurveChart, DependenceChart, IntervalList, ShapSummary, WARM,
} from './charts/charts'
import { Button, Disclosure, Facts, Notice, Section, Skeleton, Tabs } from './ui'

const TABS = [
  { id: 'models', label: 'Models' }, { id: 'calibration', label: 'Calibration' }, { id: 'validation', label: 'Validation' },
  { id: 'explainability', label: 'Explainability' }, { id: 'data', label: 'Data' },
]
const STACK = 'space-y-14'
const PAIR = 'grid gap-x-12 gap-y-12 md:grid-cols-2'

function Models({ m }) {
  const [focus, setFocus] = useState(m.selection.model)
  const row = m.model_comparison.find((r) => r.model === focus)
  const test = m.dataset.splits.test
  const cell = 'py-2.5 pl-3 text-right tabular-nums'
  const wide = `${cell} hidden md:table-cell`
  return (
    <div className={STACK}>
      <Section title="Model comparison" intro={`Scored once on ${test.n} papers from ${test.years}, of which ${test.positives} were retracted. Select a model to highlight it in the charts.`}>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-outline-variant/60 text-xs text-outline">
              <th scope="col" className="py-2 text-left font-medium">Model</th>
              <th scope="col" className="pl-3 text-right font-medium">ROC-AUC</th><th scope="col" className="pl-3 text-right font-medium">PR-AUC</th>
              {['Precision', 'Recall'].map((h) => <th key={h} scope="col" className="hidden pl-3 text-right font-medium md:table-cell">{h}</th>)}
              <th scope="col" className="pl-3 text-right font-medium">F1</th>
              {['MCC', 'Brier', 'CV PR-AUC'].map((h) => <th key={h} scope="col" className="hidden pl-3 text-right font-medium md:table-cell">{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {m.model_comparison.map((r) => (
              <tr key={r.model} className={`border-b border-outline-variant/30 ${r.model === focus ? 'bg-surface-container' : ''}`}>
                <th scope="row" className="text-left font-normal">
                  <button type="button" aria-pressed={r.model === focus} onClick={() => setFocus(r.model)} className="min-h-11 w-full px-2 text-left hover:text-primary">
                    <span className={r.selected ? 'font-medium' : ''}>{r.model}</span>
                    {r.selected && <>{' '}<span className="ml-1 text-xs text-primary">selected</span></>}
                    {r.kind === 'baseline' && <>{' '}<span className="ml-1 text-xs text-outline">baseline</span></>}
                  </button>
                </th>
                <td className={cell}>{num(r.roc_auc, 2)}</td><td className={cell}>{num(r.pr_auc, 2)}</td>
                <td className={wide}>{num(r.precision, 2)}</td><td className={wide}>{num(r.recall, 2)}</td>
                <td className={cell}>{num(r.f1, 2)}</td>
                <td className={wide}>{num(r.mcc, 2)}</td><td className={wide}>{num(r.brier_score)}</td><td className={wide}>{num(r.cv_pr_auc, 2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-4 max-w-prose text-sm leading-relaxed text-outline">
          A model that guesses scores 0.50 for ROC-AUC and {num(m.headline.prevalence, 2)} for PR-AUC. A lower Brier score is better.
        </p>
      </Section>
      <Section title="Why this model?">
        <p className="max-w-prose text-sm leading-relaxed text-on-surface-variant">{m.selection.reason} The test results played no part in the choice.</p>
      </Section>
      <div className={PAIR}>
        <CurveChart title="ROC curve" rows={m.model_comparison} curve="roc" focus={focus} xLabel="False positive rate" yLabel="True positive rate" metric={{ key: 'roc_auc', label: 'ROC-AUC' }} reference="diagonal" />
        <CurveChart title="Precision-recall curve" rows={m.model_comparison} curve="pr" focus={focus} xLabel="Recall" yLabel="Precision" metric={{ key: 'pr_auc', label: 'PR-AUC' }} reference={m.headline.prevalence} />
      </div>
      <div className={PAIR}>
        <ConfusionMatrix title={`Confusion matrix: ${focus}`} note={`Flagged when the calibrated probability is at least ${num(row.threshold, 2)}. This cut-off was set on development data.`} matrix={row.confusion_matrix} />
        <div>
          <p className="mb-4 text-sm font-medium">{focus} in detail</p>
          <Facts className="grid-cols-2" items={[
            ['ROC-AUC, 95% interval', range(row.ci.roc_auc)], ['PR-AUC, 95% interval', range(row.ci.pr_auc)],
            ['Precision, 95% interval', range(row.ci.precision)], ['Recall, 95% interval', range(row.ci.recall)],
            ['Accuracy', num(row.accuracy, 2)], ['Log loss', num(row.log_loss)],
          ]} />
        </div>
      </div>
      <div>
        <Disclosure title="Handling class imbalance" summary={m.selection.imbalance.selected}>
          <BarList title="Cross-validated PR-AUC" note="Same XGBoost settings. SMOTE was applied inside the training folds only. The simplest option within one standard error of the best is used." format={(v) => num(v)}
            items={m.selection.imbalance.rows.map((r) => ({ label: r.strategy, bars: [{ value: r.cv_pr_auc }] }))} />
        </Disclosure>
        <Disclosure title="Results from the previous version">
          {m.history.map((h) => (
            <div key={h.version} className="max-w-prose space-y-2 text-sm leading-relaxed text-on-surface-variant">
              <p>Version {h.version}, {h.model}: ROC-AUC {num(h.roc_auc)}, PR-AUC {num(h.pr_auc)}, Brier score {num(h.brier_score)}, tested on {h.test_n} papers.</p>
              <p>{h.note}</p>
            </div>
          ))}
        </Disclosure>
      </div>
    </div>
  )
}

function Calibration({ m }) {
  const cal = m.calibration
  const adjust = cal.prevalence_adjustment
  const { categories: cats } = m
  return (
    <div className={STACK}>
      <div className={PAIR}>
        <CalibrationChart title="Calibration on the test set" note="Points on the dotted line mean predicted and observed rates agree." series={['Uncalibrated', 'Platt scaling'].map((name) => ({ name, points: cal.test[name].points }))} />
        <div>
          <p className="text-sm font-medium">Calibration methods compared</p>
          <p className="mt-0.5 text-sm leading-relaxed text-outline">On out-of-fold development predictions. Lower is better.</p>
          <table className="mt-4 w-full text-sm">
            <thead><tr className="border-b border-outline-variant/60 text-xs text-outline"><th scope="col" className="py-2 text-left font-medium">Method</th>{['Brier', 'Log loss', 'Calibration error'].map((h) => <th key={h} scope="col" className="pl-3 text-right font-medium">{h}</th>)}</tr></thead>
            <tbody>{['Uncalibrated', 'Platt scaling', 'Isotonic'].map((name) => [name, cal.development[name]]).map(([name, c]) => (
              <tr key={name} className="border-b border-outline-variant/30"><th scope="row" className="py-2.5 text-left font-normal">{name}</th>
                {[c.brier_score, c.log_loss, c.expected_calibration_error].map((v, i) => <td key={i} className="pl-3 text-right tabular-nums">{num(v)}</td>)}</tr>))}
            </tbody>
          </table>
        </div>
      </div>
      <Section title="Risk categories" intro={cats.rule}>
        <div className="space-y-9">
          <BarList title="Observed retraction rate in each category" format={(v) => pct(v)} max={1}
            legend={[{ label: 'Development', color: '#5a5c6e' }, { label: 'Test', color: ACCENT }]}
            items={cats.test.map((c, i) => ({
              label: `${c.category}, ${c.score_min} to ${c.score_max}`,
              bars: [['Development', cats.development[i], '#5a5c6e'], ['Test', c, ACCENT]].filter(([, r]) => r.papers).map(([name, r, color]) => ({
                name, value: r.observed_rate, color, detail: `${r.retracted} of ${r.papers} papers, 95% interval ${pct(r.ci[0])} to ${pct(r.ci[1])}` })),
            }))} />
          <table className="w-full text-sm">
            <caption className="sr-only">Test set results by category</caption>
            <thead><tr className="border-b border-outline-variant/60 text-xs text-outline"><th scope="col" className="py-2 text-left font-medium">Category (test set)</th><th scope="col" className="pl-3 text-right font-medium">Papers</th><th scope="col" className="pl-3 text-right font-medium">Retracted</th><th scope="col" className="pl-3 text-right font-medium">Rate (95% interval)</th></tr></thead>
            <tbody>{cats.test.map((c) => (
              <tr key={c.category} className="border-b border-outline-variant/30"><th scope="row" className="py-2.5 text-left font-normal">{c.category}</th><td className="pl-3 text-right tabular-nums">{c.papers}</td><td className="pl-3 text-right tabular-nums">{c.retracted}</td>
                <td className="pl-3 text-right tabular-nums">{c.papers ? `${pct(c.observed_rate)} (${pct(c.ci[0])} to ${pct(c.ci[1])})` : 'No papers'}</td></tr>))}
            </tbody>
          </table>
        </div>
      </Section>
      {adjust && (
        <Section title="What scores mean outside the study" intro={`In the study, ${pct(adjust.study_rate)} of papers were retracted. Across comparable journal articles the share is about ${pct(adjust.rate, 3)}.`}>
          <table className="w-full max-w-md text-sm">
            <thead><tr className="border-b border-outline-variant/60 text-xs text-outline"><th scope="col" className="py-2 text-left font-medium">Score</th><th scope="col" className="text-right font-medium">Rough real-world probability</th></tr></thead>
            <tbody>{adjust.examples.map((e) => <tr key={e.score} className="border-b border-outline-variant/30"><th scope="row" className="py-2.5 text-left font-normal">{e.score}</th><td className="text-right tabular-nums">{pct(e.adjusted_probability, 3)}</td></tr>)}</tbody>
          </table>
          <p className="mt-4 max-w-prose text-sm leading-relaxed text-outline">An approximation. It assumes the study’s papers resemble the wider literature, which matching only partly ensures.</p>
        </Section>
      )}
    </div>
  )
}

function Validation({ m }) {
  const diff = m.paired_differences
  const gap = (d) => `${d.difference > 0 ? '+' : ''}${num(d.difference, 2)} (95% interval ${range(d.ci)})`
  return (
    <div className={STACK}>
      <p className="max-w-prose text-sm leading-relaxed text-on-surface-variant">One split can flatter a model. These checks ask whether it still works for later papers, new journals, new authors and a separately collected sample.</p>
      <div className={PAIR}>
        <IntervalList title="ROC-AUC by setting" rows={m.validation} metric="roc_auc" reference={{ label: 'Guessing (0.5)', value: () => 0.5 }} />
        <IntervalList title="PR-AUC by setting" rows={m.validation} metric="pr_auc" reference={{ label: 'Guessing (share retracted)', value: (r) => r.prevalence }} />
      </div>
      <div>
        {m.validation.map((v) => (
          <Disclosure key={v.name} title={v.name} summary={`${count(v.n)} papers`}>
            <p className="mb-5 max-w-prose text-sm leading-relaxed text-on-surface-variant">{v.note}</p>
            <Facts className="grid-cols-2 sm:grid-cols-4" items={[['Retracted', `${v.positives} (${pct(v.prevalence)})`], ['Precision', num(v.precision, 2)], ['Recall', num(v.recall, 2)], ['F1', num(v.f1, 2)], ['MCC', num(v.mcc, 2)], ['Brier score', num(v.brier_score)], ['ROC-AUC', range(v.ci.roc_auc)], ['PR-AUC', range(v.ci.pr_auc)]]} />
          </Disclosure>
        ))}
      </div>
      <Section title="Difference from simpler approaches" intro="PR-AUC on the same test papers. An interval that includes 0 means the difference is not established.">
        <Facts items={[['Compared with the journal’s retraction rate alone', gap(diff.versus_journal_baseline)], ['Compared with logistic regression', m.selection.model === 'Logistic Regression' ? 'This is the selected model' : gap(diff.versus_logistic_regression)]]} />
      </Section>
    </div>
  )
}

function Explainability({ m }) {
  const x = m.explainability
  const used = x.importance.filter((f) => f.mean_abs_shap > 0)
  const unused = x.importance.filter((f) => f.mean_abs_shap === 0).map((f) => f.label)
  const change = (v) => `${v > 0 ? '+' : ''}${num(v)}`
  return (
    <div className={STACK}>
      <div>
      <BarList title="Global feature importance" note={`Average size of each signal’s contribution over ${x.n} test papers, in ${x.unit}. ${x.method}.`} format={(v) => num(v, 2)}
        items={used.map((f) => ({ label: f.label, bars: [{ value: f.mean_abs_shap }] }))} />
      {unused.length > 0 && <p className="mt-5 max-w-prose text-sm leading-relaxed text-on-surface-variant">Not used by this model: {unused.join(', ')}. Tuning removed them because they added nothing beyond the other signals.</p>}
      </div>
      <ShapSummary title="SHAP summary" note="Each dot is one test paper. Its position shows how far that signal moved the score." rows={x.summary.filter((row) => used.some((f) => f.feature === row.feature))} unit={x.unit} />
      <Disclosure title="How each signal’s effect changes with its value" summary="Dependence plots">
        <div className="grid gap-10 sm:grid-cols-2">{x.dependence.filter((row) => used.some((f) => f.feature === row.feature)).map((row) => <DependenceChart key={row.feature} row={row} unit={x.unit} />)}</div>
      </Disclosure>
      <Section title="What happens without a group of signals?" intro="Change in cross-validated PR-AUC when the group is removed. Values near zero mean the others can replace it.">
        <Facts className="sm:grid-cols-3" items={m.robustness.group_ablation.map((g) => [g.removed, change(g.change)])} />
      </Section>
      <Notice><p>SHAP describes how the model uses its inputs. It does not show what causes retractions.</p></Notice>
    </div>
  )
}

function Data({ m }) {
  const { study, external, splits, author_overlap: overlap } = m.dataset
  const label = Object.fromEntries(m.feature_definitions.map((f) => [f.feature, f.label]))
  const legend = [{ label: 'Not retracted', color: COOL }, { label: 'Retracted', color: WARM }]
  const missing = Object.entries(study.missingness).filter(([, v]) => v.missing_pct > 0).sort((a, b) => b[1].missing_pct - a[1].missing_pct)
  const shortcut = m.robustness.missingness_shortcut
  return (
    <div className={STACK}>
      <Section title="How the papers are used">
        <Facts className="sm:grid-cols-3" items={[['development', 'Development'], ['test', 'Test'], ['external', 'External']].map(([k, name]) => [name, `${count(splits[k].n)} papers, ${splits[k].positives} retracted, published ${splits[k].years}`])} />
      </Section>
      <BarList title="Class distribution by publication year" legend={legend} format={(v) => count(v)}
        items={Object.entries(study.by_year).map(([year, v]) => ({ label: year, bars: [{ name: 'Not retracted', value: v.controls, color: COOL }, { name: 'Retracted', value: v.retracted, color: WARM }] }))} />
      <div>
        <BarList title="Missing data by class" legend={legend} max={100} format={(v) => `${v}%`} note="Large gaps between the classes could let a model cheat by noticing what is missing."
          items={missing.map(([k, v]) => ({ label: label[k], bars: [{ name: 'Not retracted', value: v.control_pct, color: COOL }, { name: 'Retracted', value: v.retracted_pct, color: WARM }] }))} />
        <p className="mt-5 max-w-prose text-sm leading-relaxed text-on-surface-variant">
          A test model that sees only which values are missing reaches a cross-validated ROC-AUC of {num(shortcut.cv_roc_auc, 2)}, where 0.5 means no information. The real model never receives missingness flags.
        </p>
      </div>
      <Facts items={[
        ['Sources', m.dataset.sources.join(', ')], ['Collected', longDate(m.dataset.built_at)],
        ['Journals in the study', count(study.journals)], ['External sample', `${count(external.papers)} papers from ${count(external.journals)} journals`],
        ['Near-duplicate titles removed', count(m.dataset.near_duplicates_removed.development_vs_test.length + m.dataset.near_duplicates_removed.development_vs_external.length)],
        ['Test papers sharing an author with development', `${overlap.test_papers_sharing_an_author} of ${overlap.test_papers}`],
      ]} />
    </div>
  )
}

const PANELS = { models: Models, calibration: Calibration, validation: Validation, explainability: Explainability, data: Data }

export default function AnalyticsView({ metrics, onRetry }) {
  const [tab, setTab] = useState('models')
  const heading = <h1 className="text-2xl font-semibold sm:text-3xl">Model Analytics</h1>
  if (metrics.state === 'loading') {
    return <div aria-busy="true">{heading}<p role="status" className="sr-only">Loading evaluation results</p><Skeleton className="mt-6 h-4 w-2/3" /><Skeleton className="mt-10 h-24 w-full" /><Skeleton className="mt-8 h-72 w-full" /></div>
  }
  if (metrics.state === 'error') {
    return <div>{heading}<div className="mt-8 max-w-2xl"><Notice tone="error" title="Evaluation results are unavailable" action={<Button variant="secondary" onClick={onRetry}>Try again</Button>}><p>{metrics.message}</p></Notice></div></div>
  }
  const m = metrics.data
  const Panel = PANELS[tab]
  const { study } = m.dataset
  return (
    <div>
      {heading}
      <p className="mt-3 max-w-prose leading-relaxed text-on-surface-variant">
        The selected model is a calibrated {m.selection.model}. On papers published after its training period it reaches a ROC-AUC
        of {num(m.headline.roc_auc, 2)} (95% interval {range(m.headline.ci.roc_auc)}).
      </p>
      <dl className="mt-9 grid grid-cols-2 gap-x-8 gap-y-6 border-y border-outline-variant/50 py-6 sm:grid-cols-4">
        {[['Study papers', count(study.papers)], ['Retracted', count(study.retracted)], ['Not retracted', count(study.controls)], ['Test papers', `${count(m.dataset.splits.test.n)} from ${m.dataset.splits.test.years}`]].map(([name, value]) => (
          <div key={name}><dt className="text-sm text-outline">{name}</dt><dd className="mt-1 text-xl font-semibold tabular-nums">{value}</dd></div>
        ))}
      </dl>
      <div className="mt-10"><Tabs tabs={TABS} active={tab} onChange={setTab} idBase="analytics" label="Analytics sections" /></div>
      <div role="tabpanel" id="analytics-panel" aria-labelledby={`analytics-tab-${tab}`} className="pt-10"><Panel m={m} /></div>
    </div>
  )
}
