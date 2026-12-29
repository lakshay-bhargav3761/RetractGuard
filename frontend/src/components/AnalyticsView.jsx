import React, { useState } from 'react'
import { contribution, count, longDate, num, oneIn, pct, range, shapUnit } from '../lib/format'
import {
  BarList, CalibrationChart, ConfusionMatrix, COOL, CurveChart, DependenceChart, IntervalList, LEVEL_COLORS, ModelComparison,
  QUIET, ScoreHistogram, ShapSummary, WARM,
} from './charts/charts'
import { Button, Card, DataTable, Disclosure, Facts, Hint, Notice, RiskLevel, Skeleton, Tabs } from './ui'

const TABS = [
  { id: 'models', label: 'Models' }, { id: 'curves', label: 'Curves and cut-off' }, { id: 'calibration', label: 'Calibration and risk' },
  { id: 'validation', label: 'Validation' }, { id: 'explainability', label: 'Explainability' }, { id: 'data', label: 'Data' },
]
const STACK = 'space-y-6'
const PAIR = 'grid gap-6 lg:grid-cols-2'
const signed = (v, digits = 3) => `${v > 0 ? '+' : ''}${num(v, digits)}`

function Kpis({ m }) {
  const h = m.headline
  const items = [
    ['roc_auc', 'ROC-AUC', `The chance that a retracted paper scores above one that was not. Guessing gives 0.5.`],
    ['pr_auc', 'PR-AUC', `Precision averaged over all levels of recall. Guessing gives ${num(h.prevalence, 2)}, the share of retracted papers.`],
    ['precision', 'Precision', 'Of the papers flagged at the cut-off, the share that were later retracted.'],
    ['recall', 'Recall', 'Of the papers later retracted, the share flagged at the cut-off.'],
    ['f1', 'F1', 'The harmonic mean of precision and recall at the cut-off.'],
    ['mcc', 'MCC', 'Agreement between flags and outcomes, from -1 to 1. Guessing gives 0.'],
    ['brier_score', 'Brier score', `Average squared error of the probabilities. Lower is better. Always answering ${pct(h.prevalence)} would give ${num(h.prevalence * (1 - h.prevalence), 3)}.`],
  ]
  return (
    <dl className="card grid grid-cols-2 gap-px overflow-visible sm:grid-cols-4 lg:grid-cols-7">
      {items.map(([key, name, text]) => (
        <div key={key} className="px-4 py-4">
          <dt className="flex items-center gap-1 text-xs text-outline">{name}<Hint label={name}>{text}</Hint></dt>
          <dd className="mt-1">
            <span className="block text-2xl font-semibold tabular-nums tracking-tight">{num(h[key])}</span>
            <span className="mt-1 block text-xs tabular-nums text-outline">{range(h.ci[key])}</span>
          </dd>
        </div>
      ))}
    </dl>
  )
}

function Models({ m, focus, setFocus, openCurves }) {
  const row = m.model_comparison.find((r) => r.model === focus)
  const test = m.dataset.splits.test
  // Rows run from the simplest model to the most complex. Name a simpler one that only just missed the rule.
  const tuned = m.model_comparison.filter((r) => r.cv_pr_auc_se)
  const best = tuned.reduce((a, b) => (b.cv_pr_auc > a.cv_pr_auc ? b : a))
  const floor = best.cv_pr_auc - best.cv_pr_auc_se
  const close = tuned.slice(0, tuned.findIndex((r) => r.model === m.selection.model)).find((r) => floor - r.cv_pr_auc < 0.005)
  return (
    <div className={STACK}>
      <Card as="div">
        <ModelComparison rows={m.model_comparison} focus={focus} onFocus={setFocus}
          note={`Test set: ${test.n} papers from ${test.years}, of which ${test.positives} were retracted. Choose a model for its details.`} />
      </Card>
      <div className={PAIR}>
        <Card title={`${focus} in detail`} action={<Button variant="secondary" onClick={openCurves}>See its curves</Button>}>
          <Facts className="grid-cols-2" items={[
            ['ROC-AUC, 95% interval', `${num(row.roc_auc)} (${range(row.ci.roc_auc)})`], ['PR-AUC, 95% interval', `${num(row.pr_auc)} (${range(row.ci.pr_auc)})`],
            ['Precision', `${num(row.precision)} (${range(row.ci.precision)})`], ['Recall', `${num(row.recall)} (${range(row.ci.recall)})`],
            ['Accuracy', num(row.accuracy)], ['Cut-off', num(row.threshold)],
          ]} />
        </Card>
        <Card title="Why this model?">
          <p className="prose-text">{m.selection.reason}</p>
          {close && <p className="prose-text mt-3">It was a close call. {close.model} is simpler still and missed the limit of {num(floor, 4)} by only {num(floor - close.cv_pr_auc, 4)}.</p>}
          <p className="prose-text mt-3">The choice used development papers only. Several models score slightly higher on the test set, but choosing by test score would make that score too optimistic.</p>
        </Card>
      </div>
      <Card as="div" className="!py-1">
        <Disclosure title="Handling class imbalance" summary={m.selection.imbalance.selected === 'None' ? 'No correction used' : m.selection.imbalance.selected}>
          <BarList title="Cross-validated PR-AUC" note="Same XGBoost settings. SMOTE was applied inside the training folds only. The simplest option within one standard error of the best is used." format={(v) => num(v)}
            items={m.selection.imbalance.rows.map((r) => ({ label: r.strategy === 'None' ? 'No correction' : r.strategy, bars: [{ value: r.cv_pr_auc, rows: [['Standard error', num(r.cv_pr_auc_se)]] }] }))} />
        </Disclosure>
        <Disclosure title="Results from the previous version" summary="Not comparable">
          {m.history.map((h) => (
            <div key={h.version} className="prose-text space-y-2">
              <p>Version {h.version}, {h.model}: ROC-AUC {num(h.roc_auc)}, PR-AUC {num(h.pr_auc)}, Brier score {num(h.brier_score)}, tested on {h.test_n} papers.</p>
              <p>{h.note}</p>
            </div>
          ))}
        </Disclosure>
      </Card>
    </div>
  )
}

function Curves({ m, focus, setFocus }) {
  const row = m.model_comparison.find((r) => r.model === focus)
  const [chosen, setChosen] = useState(null) // null keeps the released cut-off
  const positives = row.positives
  const negatives = row.n - positives
  const [, tp, fp] = chosen == null ? [0, row.confusion_matrix.tp, row.confusion_matrix.fp] : row.operating_points[Math.round(chosen * 100)]
  const matrix = { tp, fp, fn: positives - tp, tn: negatives - fp }
  const precision = tp + fp ? tp / (tp + fp) : null
  const cut = chosen ?? row.threshold
  const highest = row.operating_points.reduce((top, [t, a, b]) => (a + b > 0 ? t : top), 0)
  return (
    <div className={STACK}>
      <Card title="Choose a cut-off" intro="Papers at or above the cut-off are flagged. Move it to see the trade-off between catching retracted papers and raising false alarms."
        action={(
          <div className="flex items-center gap-2 text-sm text-outline"><label htmlFor="curve-model">Model</label>
            <select id="curve-model" value={focus} onChange={(e) => { setFocus(e.target.value); setChosen(null) }} className="h-10 rounded-lg border border-outline-variant bg-surface px-2.5 text-sm text-on-surface">
              {m.model_comparison.filter((r) => r.kind !== 'baseline').map((r) => <option key={r.model}>{r.model}</option>)}
              {row.kind === 'baseline' && <option>{row.model}</option>}
            </select>
          </div>)}>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          <label htmlFor="cutoff" className="text-sm">Cut-off <span className="ml-1 inline-block w-12 font-semibold tabular-nums">{num(cut)}</span></label>
          <input id="cutoff" type="range" min="0" max={highest} step="0.01" value={Math.min(cut, highest)} aria-valuetext={`${num(cut, 2)}: precision ${precision == null ? 'undefined' : pct(precision)}, recall ${pct(tp / positives)}`}
            onChange={(e) => setChosen(Number(e.target.value))} className="h-11 min-w-0 flex-1 basis-56 cursor-pointer accent-primary" />
          <Button variant="quiet" disabled={chosen == null} onClick={() => setChosen(null)}>Reset to {num(row.threshold)}</Button>
        </div>
        <Facts className="mt-3 grid-cols-2 sm:grid-cols-4" items={[
          ['Papers flagged', `${tp + fp} of ${row.n}`], ['Precision', precision == null ? 'Nothing flagged' : pct(precision, 1)],
          ['Recall', pct(tp / positives, 1)], ['False alarms', `${pct(fp / negatives, 1)} of papers not retracted`],
        ]} />
        <p className="mt-4 text-sm leading-relaxed text-outline">The released cut-off gives the best F1 on development papers. Other positions here are for exploring the test results only.</p>
      </Card>
      <div className={PAIR}>
        <Card as="div"><CurveChart title="ROC curve" note="How many retracted papers are caught for each share of false alarms." rows={m.model_comparison} curve="roc" focus={focus} xLabel="False positive rate" yLabel="True positive rate"
          metric={{ key: 'roc_auc', label: 'ROC-AUC' }} reference={{ from: 0, to: 1, label: 'Guessing' }} marker={[fp / negatives, tp / positives]} /></Card>
        <Card as="div"><CurveChart title="Precision-recall curve" note="More telling than ROC when retracted papers are the minority, because it ignores easy negatives." rows={m.model_comparison} curve="pr" focus={focus} xLabel="Recall" yLabel="Precision"
          metric={{ key: 'pr_auc', label: 'PR-AUC' }} reference={{ from: row.prevalence, to: row.prevalence, label: `Guessing (${num(row.prevalence, 2)})` }} marker={precision == null ? null : [tp / positives, precision]} /></Card>
      </div>
      <Card as="div"><div className="mx-auto max-w-2xl"><ConfusionMatrix title={`Confusion matrix: ${focus}`} note={`${row.n} test papers at a cut-off of ${num(cut)}${chosen == null ? ', the released setting' : ''}. Shading shows each cell’s share of its row.`} matrix={matrix} /></div></Card>
    </div>
  )
}

function Calibration({ m }) {
  const cal = m.calibration
  const adjust = cal.prevalence_adjustment
  const { categories: cats } = m
  const evidence = [['Development', cats.development, QUIET], ['Test', cats.test, '#7c80f2'], ['External', cats.external, '#c0c1ff']]
  return (
    <div className={STACK}>
      <Notice title="Calibrated to the study, not to the real world">
        <p>{pct(m.headline.prevalence)} of the study’s papers were retracted. Among comparable real articles the share is about {pct(adjust?.rate, 3)}. The score is a relative screening indicator, never the chance that a paper will be retracted.</p>
      </Notice>
      <div className={PAIR}>
        <Card as="div"><CalibrationChart title="Calibration on the test set" note={`Points on the dotted line would mean that predicted and observed rates agree. Brier score ${num(m.headline.brier_score)}, calibration error ${num(cal.test['Platt scaling'].expected_calibration_error)}.`}
          series={['Uncalibrated', 'Platt scaling'].map((name) => ({ name, points: cal.test[name].points }))} /></Card>
        <Card title="Calibration methods compared" intro="On out-of-fold development predictions. Lower is better.">
          <DataTable caption="Calibration methods on development papers" head={['Method', 'Brier', 'Log loss', 'Error']}
            rows={['Uncalibrated', 'Platt scaling', 'Isotonic'].map((name) => [name, ...['brier_score', 'log_loss', 'expected_calibration_error'].map((k) => num(cal.development[name][k]))])} />
          <p className="prose-text mt-4">The model is already well calibrated before Platt scaling, so the adjustment is small. On later papers the calibration error rises from {num(cal.development['Platt scaling'].expected_calibration_error)} to {num(cal.test['Platt scaling'].expected_calibration_error)}.</p>
        </Card>
      </div>
      <Card as="div"><ScoreHistogram title="Where test papers fall on the score" note="The two classes overlap widely. The model shifts the odds; it does not separate them." bands={cats.score_histogram} limits={cats.boundaries} /></Card>
      <Card title="Risk categories" intro={`${cats.rule} A score exactly on a boundary belongs to the higher category.`}>
        <div className="grid gap-3 sm:grid-cols-3">
          {cats.test.map((c) => (
            <div key={c.category} className="rounded-lg border border-line bg-surface p-4">
              <div className="flex items-baseline justify-between gap-3"><RiskLevel level={c.category} /><span className="text-xs tabular-nums text-outline">{c.score_min} {c.category === 'High' ? 'and above' : `to below ${c.score_max}`}</span></div>
              <p className="mt-3 text-3xl font-semibold tabular-nums tracking-tight">{pct(c.observed_rate)}</p>
              <p className="mt-0.5 text-sm text-outline">of {c.papers} test papers were retracted</p>
              <div className="relative mt-4 h-1.5 rounded bg-surface-container-highest" aria-hidden="true">
                <span className="absolute inset-y-0 rounded" style={{ left: pct(c.ci[0], 2), width: pct(c.ci[1] - c.ci[0], 2), background: LEVEL_COLORS[c.category], opacity: 0.5 }} />
                <span className="absolute -top-1 h-3.5 w-0.5" style={{ left: pct(c.observed_rate, 2), background: LEVEL_COLORS[c.category] }} />
              </div>
              <p className="mt-2 text-xs text-outline">95% interval {pct(c.ci[0])} to {pct(c.ci[1])}</p>
            </div>
          ))}
        </div>
        <div className="mt-8">
          <BarList title="Do the categories hold up elsewhere?" note="Observed retraction rate in each category, in three separate groups of papers." format={(v) => pct(v)} max={1}
            legend={evidence.map(([label, , color]) => ({ label, color }))}
            items={cats.test.map((c, i) => ({ label: c.category, bars: evidence.filter(([, rows]) => rows[i].papers).map(([name, rows, color]) => ({
              name, value: rows[i].observed_rate, color, rows: [['Papers', rows[i].papers], ['Retracted', rows[i].retracted], ['95% interval', `${pct(rows[i].ci[0])} to ${pct(rows[i].ci[1])}`]] })) }))} />
        </div>
      </Card>
      {adjust && (
        <Card title="How much a category tells you" intro="Statistics from the study’s test set. They are not rates for ordinary papers.">
          <DataTable caption="Study statistics by category" head={['Category', 'Retracted in the study', '95% interval', 'Likelihood ratio']}
            rows={cats.test.map((c) => [c.category, `${c.retracted} of ${c.papers} (${pct(c.observed_rate)})`, `${pct(c.ci[0])} to ${pct(c.ci[1])}`, num(c.likelihood_ratio, 2)])} />
          <p className="prose-text mt-4">A likelihood ratio above 1 means the category was more common among retracted papers than among the others. Real-world rates are not shown, because this study cannot support them: its papers were matched and retractions were oversampled. A validated rate would need a representative sample of papers followed over time.</p>
        </Card>
      )}
    </div>
  )
}

function Validation({ m }) {
  const diff = m.paired_differences
  const gap = (d) => `${signed(d.difference)} (95% interval ${num(d.ci[0])} to ${num(d.ci[1])})`
  const tags = { 'Matched-set cross-validation': 'development', 'Unseen journals': 'development', 'External sample': 'separate sample' }
  const rows = (metric) => m.validation.map((v) => ({ name: v.name, tag: tags[v.name] || 'test', value: v[metric], ci: v.ci[metric], n: v.n, positives: v.positives, prevalence: v.prevalence, detail: v.note }))
  const groups = (list) => list.filter((g) => g.roc_auc != null).map((g) => ({ name: g.group, value: g.roc_auc, ci: g.ci, n: g.n, positives: g.positives }))
  const guess = { label: 'Guessing (0.5)', value: () => 0.5 }
  const s = m.subgroups
  const o = m.dataset.external_overlap
  const external = m.validation.find((v) => v.name === 'External sample')
  const small = s.external_by_field.filter((g) => g.roc_auc == null)
  return (
    <div className={STACK}>
      <div className={PAIR}>
        <Card as="div"><IntervalList title="ROC-AUC by evaluation" note="Each row is a different group of papers, so differences between rows are not improvements." rows={rows('roc_auc')} reference={guess} /></Card>
        <Card as="div"><IntervalList title="PR-AUC by evaluation" note="Comparable here because about a quarter of the papers in every group were retracted." metric="pr_auc" rows={rows('pr_auc')} reference={{ label: 'Guessing (share retracted)', value: (r) => r.prevalence }} /></Card>
      </div>
      <Card title="What each evaluation asks" className="!pb-2">
        <div className="-mt-2">
          {m.validation.map((v) => (
            <Disclosure key={v.name} title={v.name} summary={`${count(v.n)} papers`}>
              <p className="prose-text mb-5">{v.note}</p>
              <Facts className="grid-cols-2 sm:grid-cols-4" items={[['Retracted', `${v.positives} (${pct(v.prevalence)})`], ['Precision', `${num(v.precision, 2)} (${range(v.ci.precision)})`], ['Recall', `${num(v.recall, 2)} (${range(v.ci.recall)})`], ['F1', num(v.f1, 2)], ['MCC', num(v.mcc, 2)], ['Brier score', num(v.brier_score)], ['ROC-AUC', range(v.ci.roc_auc)], ['PR-AUC', range(v.ci.pr_auc)]]} />
            </Disclosure>
          ))}
        </div>
      </Card>
      <Card title="External sample in detail" intro="Retractions that were not used in development, with random journal articles instead of matched controls. It is a separate sample from the same databases, so it does not test other data sources.">
        <div className="grid gap-10 lg:grid-cols-2">
          <CalibrationChart title="Calibration on the external sample" series={[{ name: 'Platt scaling', points: external.calibration.points }]} />
          <div className="space-y-8">
            <Facts items={[
              ['Papers also in the study', o.dois_in_study], ['From a development journal', `${o.papers_in_a_development_journal} of ${o.papers}`],
              ['Sharing a development author', `${o.papers_sharing_a_development_author} of ${o.papers}`], ['Brier score', num(external.brier_score)],
            ]} />
            <IntervalList title="By publication period" rows={groups(s.external_by_period)} reference={guess} />
          </div>
        </div>
        <div className="mt-8">
          <IntervalList title="By academic field" note={`Only fields with at least ten papers of each class. The other ${small.length} fields are too small to judge.`} rows={groups(s.external_by_field)} reference={guess} />
        </div>
      </Card>
      <div className={PAIR}>
        <Card as="div"><IntervalList title="By type of control" note="The same retracted test papers, compared with each kind of matched paper." rows={groups(s.test_by_control_type)} reference={guess} /></Card>
        <Card title="Difference from simpler approaches" intro="PR-AUC on the same test papers. An interval that includes 0 means that the difference is not established.">
          <Facts className="grid-cols-1" items={[['Compared with the journal’s retraction rate alone', gap(diff.versus_journal_baseline)], ['Compared with logistic regression', m.selection.model === 'Logistic Regression' ? 'This is the selected model' : gap(diff.versus_logistic_regression)]]} />
        </Card>
      </div>
    </div>
  )
}

function Explainability({ m }) {
  const x = m.explainability
  const about = Object.fromEntries(m.feature_definitions.map((f) => [f.feature, f.plain_language]))
  const used = x.importance.filter((f) => f.mean_abs_shap > 0)
  const unused = x.importance.filter((f) => f.mean_abs_shap === 0).map((f) => f.label)
  const kept = (row) => used.some((f) => f.feature === row.feature)
  const unit = shapUnit(x.unit)
  return (
    <div className={STACK}>
      <Notice><p>SHAP describes how the model used its inputs. It does not show what causes retractions.</p></Notice>
      <Card as="div">
        <BarList wide title="Global feature importance" note={`Average size of each signal’s contribution over ${x.n} test papers, in ${unit}${unit === 'points' ? ' on the 0 to 100 scale, before calibration' : ''}. ${x.method}.`}
          format={(v) => contribution(v, x.unit).replace('+', '')} items={used.map((f) => ({ label: f.label, detail: about[f.feature], bars: [{ name: 'Average contribution', value: f.mean_abs_shap, rows: [['Share of all effects', pct(f.importance)]] }] }))} />
        {unused.length > 0 && <p className="prose-text mt-5">Not used by this model: {unused.join(', ')}.</p>}
      </Card>
      <Card as="div"><ShapSummary title="SHAP summary" note="Each dot is one test paper. Its position shows how far that signal moved the score." rows={x.summary.filter(kept)} unit={x.unit} describe={about} /></Card>
      <Card as="div" className="!py-1">
        <Disclosure title="How each signal’s effect changes with its value" summary="Dependence plots">
          <div className="grid gap-10 sm:grid-cols-2">{x.dependence.filter(kept).map((row) => <DependenceChart key={row.feature} row={row} unit={x.unit} description={about[row.feature]} />)}</div>
        </Disclosure>
      </Card>
      <Card title="What happens without a group of signals?" intro="Change in cross-validated PR-AUC when the group is removed. Values near zero mean that the others can replace it.">
        <Facts className="sm:grid-cols-3" items={m.robustness.group_ablation.map((g) => [g.removed, signed(g.change)])} />
      </Card>
    </div>
  )
}

function Data({ m }) {
  const { study, external, splits, author_overlap: overlap, fields } = m.dataset
  const label = Object.fromEntries(m.feature_definitions.map((f) => [f.feature, f.label]))
  const legend = [{ label: 'Not retracted', color: COOL }, { label: 'Retracted', color: WARM }]
  const missing = Object.entries(study.missingness).filter(([, v]) => v.missing_pct > 0).sort((a, b) => b[1].missing_pct - a[1].missing_pct)
  const shortcut = m.robustness.missingness_shortcut
  const audit = m.robustness.missingness_audit
  const split = (v) => [{ name: 'Not retracted', value: v.control_pct, color: COOL }, { name: 'Retracted', value: v.retracted_pct, color: WARM }]
  return (
    <div className={STACK}>
      <Card title="How the papers are used" intro="Each retracted paper has three controls. Matched papers always stay in the same split.">
        <div className="grid gap-3 sm:grid-cols-3">
          {[['development', 'Development', 'Tuning, selection and calibration'], ['test', 'Test', 'Never used for training or selection'], ['external', 'External', 'Separate sample, no matching']].map(([k, name, use]) => (
            <div key={k} className="rounded-lg border border-line bg-surface p-4">
              <p className="text-sm text-outline">{name}</p><p className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">{count(splits[k].n)}</p>
              <p className="mt-1 text-sm text-on-surface-variant">{splits[k].positives} retracted, published {splits[k].years}</p><p className="mt-1 text-xs text-outline">{use}</p>
            </div>
          ))}
        </div>
      </Card>
      <div className={PAIR}>
        <Card as="div"><BarList title="Papers by publication year" legend={legend} format={(v) => count(v)} note={`All ${count(study.papers)} study papers. The test year ${splits.test.years} has ${count(splits.test.n - splits.test.positives)} not retracted and ${count(splits.test.positives)} retracted, ${count(splits.test.n)} in total.`}
          items={Object.entries(study.by_year).map(([year, v]) => ({ label: year, bars: [{ name: 'Not retracted', value: v.controls, color: COOL }, { name: 'Retracted', value: v.retracted, color: WARM }] }))} /></Card>
        <Card as="div"><BarList title="Largest academic fields" format={(v) => count(v)} note={`The study covers ${study.fields} fields and ${count(study.journals)} journals.`}
          items={fields.slice(0, 10).map((f) => ({ label: f.field, bars: [{ name: 'Papers', value: f.papers, rows: [['Retracted', f.retracted]] }] }))} /></Card>
      </div>
      <Card title="Missing data" intro={`Review time is the only signal with substantial gaps, because many publishers do not share editorial dates. A test model that sees only which values are missing reaches a ROC-AUC of ${num(shortcut.cv_roc_auc)}, where 0.5 means no information.`}>
        <div className="grid gap-10 lg:grid-cols-2">
          <BarList title="By signal" legend={legend} max={100} format={(v) => `${v}%`} items={missing.map(([k, v]) => ({ label: label[k], bars: split(v) }))} />
          <BarList title="Review time by year" note="Development papers." legend={legend} max={100} format={(v) => `${v}%`} items={audit.by_year.map((v) => ({ label: v.group, bars: split(v) }))} />
        </div>
        <p className="prose-text mt-6">
          Gaps are more common among papers that were not retracted, so missingness is not random. The model never receives a missingness flag, and removing review time altogether changes its cross-validated PR-AUC
          from {num(audit.cv_with_feature.cv_pr_auc)} to {num(audit.cv_without_feature.cv_pr_auc)}. Its ROC-AUC is {num(audit.roc_auc_when_available, 2)} where review time is known and {num(audit.roc_auc_when_missing, 2)} where it is missing.
        </p>
      </Card>
      <Card title="Provenance">
        <Facts className="sm:grid-cols-3" items={[
          ['Sources', m.dataset.sources.join(', ')], ['Collected', longDate(m.dataset.built_at)], ['External sample', `${count(external.papers)} papers from ${count(external.journals)} journals`],
          ['Near-duplicate titles removed', count(m.dataset.near_duplicates_removed.development_vs_test.length + m.dataset.near_duplicates_removed.development_vs_external.length)],
          ['Test papers sharing an author with development', `${overlap.test_papers_sharing_an_author} of ${overlap.test_papers}`],
          ['Data fingerprint', <code key="f" className="text-xs">{m.evaluation_config.study_sha256.slice(0, 16)}</code>],
        ]} />
      </Card>
    </div>
  )
}

const PANELS = { models: Models, curves: Curves, calibration: Calibration, validation: Validation, explainability: Explainability, data: Data }

export default function AnalyticsView({ metrics, onRetry }) {
  const [tab, setTab] = useState('models')
  const [focus, setFocus] = useState(null)
  const heading = <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Model Analytics</h1>
  if (metrics.state === 'loading' || metrics.state === 'idle') {
    return <div aria-busy="true">{heading}<p role="status" className="sr-only">Loading evaluation results</p><Skeleton className="mt-6 h-4 w-2/3" /><Skeleton className="mt-8 h-24 w-full !rounded-xl" /><Skeleton className="mt-8 h-96 w-full !rounded-xl" /></div>
  }
  if (metrics.state === 'error') {
    return <div>{heading}<div className="mt-8 max-w-2xl"><Notice tone="error" title="Evaluation results are unavailable" action={<Button variant="secondary" onClick={onRetry}>Try again</Button>}><p>{metrics.message}</p></Notice></div></div>
  }
  const m = metrics.data
  const Panel = PANELS[tab]
  const test = m.dataset.splits.test
  return (
    <div>
      {heading}
      <p className="mt-3 max-w-prose leading-relaxed text-on-surface-variant">
        The released model is a calibrated {m.selection.model}, version {m.model_version}. These are its results on {test.n} papers
        from {test.years}, published after its training papers. Ranges are 95% intervals.
      </p>
      <div className="mt-7"><Kpis m={m} /></div>
      <div className="sticky top-14 z-10 -mx-4 mt-8 bg-surface/95 px-4 backdrop-blur-sm max-sm:static sm:-mx-6 sm:px-6"><Tabs tabs={TABS} active={tab} onChange={setTab} idBase="analytics" label="Analytics sections" /></div>
      <div role="tabpanel" id="analytics-panel" aria-labelledby={`analytics-tab-${tab}`} className="pt-6">
        <Panel key={tab} m={m} focus={focus ?? m.selection.model} setFocus={setFocus} openCurves={() => setTab('curves')} />
      </div>
    </div>
  )
}
