import React from 'react'
import { count, longDate, num, pct, range } from '../lib/format'
import { Disclosure } from './ui'

function Timeline() {
  const mark = (x, title, sub, anchor = 'middle') => (
    <g><circle cx={x} cy="58" r="6" fill="#c0c1ff" /><text x={x} y="34" textAnchor={anchor} fill="#dfe2f1" fontSize="13" fontWeight="600">{title}</text><text x={x} y="88" textAnchor={anchor} fill="#908fa0" fontSize="12">{sub}</text></g>
  )
  return (
    <svg viewBox="0 0 640 134" className="!mt-6 h-auto w-full" role="img" aria-label="Timeline: publication, observation 24 months later, end of the prediction window at 60 months">
      <line x1="40" x2="250" y1="58" y2="58" stroke="#3f93d6" strokeWidth="4" /><line x1="250" x2="600" y1="58" y2="58" stroke="#d9784a" strokeWidth="4" />
      {mark(40, 'Publication', 'Month 0', 'start')}{mark(250, 'Observation', 'Month 24')}{mark(600, 'Outcome known', 'Month 60', 'end')}
      <text x="145" y="122" textAnchor="middle" fill="#c7c4d7" fontSize="13">Signals are collected</text><text x="425" y="122" textAnchor="middle" fill="#c7c4d7" fontSize="13">Was it retracted in this window?</text>
    </svg>
  )
}

function Pipeline() {
  const steps = [['Identify', 'Find the paper by its DOI'], ['Collect', 'Fetch author, citation and journal records'], ['Measure', 'Compute 14 signals at month 24'], ['Score', 'Apply the calibrated model'], ['Explain', 'Show what moved the score']]
  return (
    <ol className="!mt-6 grid gap-x-6 gap-y-4 sm:grid-cols-5">
      {steps.map(([name, text], i) => (
        <li key={name} className="border-t-2 border-primary/60 pt-3 text-sm"><span className="font-medium text-on-surface">{i + 1}. {name}</span><span className="mt-1 block leading-relaxed text-outline">{text}</span></li>
      ))}
    </ol>
  )
}

function FeatureAudit({ features }) {
  return (
    <div className="divide-y divide-outline-variant/30">
      {features.map((f) => (
        <div key={f.feature} className="py-4 text-sm leading-relaxed">
          <p className="font-medium text-on-surface">{f.label} <code className="ml-1 break-all text-xs font-normal text-outline">{f.feature}</code></p>
          <p className="mt-1 text-on-surface-variant">{f.calculation}</p>
          <p className="mt-1 text-outline">Source: {f.source_name}. Measured at: {f.measured_at.toLowerCase()}. {f.historical_availability} Leakage risk: {f.leakage_risk.charAt(0).toLowerCase() + f.leakage_risk.slice(1)}{f.leakage_risk.endsWith('.') ? '' : '.'}</p>
        </div>
      ))}
    </div>
  )
}

export default function MethodologyView({ metrics: m }) {
  const study = m?.dataset.study
  const sections = [
    ['What RetractGuard does', <>
      <p>RetractGuard compares a paper’s publication record with those of papers that were later retracted, and reports how similar it is. It helps people decide which papers deserve a closer look.</p>
      <p>It does not read the paper, detect misconduct or decide whether research is sound. Papers are also retracted for honest mistakes.</p></>],
    ['How screening works', <><p>Each analysis follows the same five steps. If a source has no data for a signal, the signal is shown as unavailable.</p><Pipeline /></>],
    ['Data sources', <ul className="list-disc space-y-1.5 pl-5">
      <li>Retraction Watch: which papers were retracted, when and why.</li><li>OpenAlex: authors, citations, references and journals.</li>
      <li>Crossref: DOI records and editorial dates.</li><li>PubMed: received and accepted dates that Crossref lacks.</li></ul>],
    ['Dataset construction', <>
      <p>{study ? `The study has ${count(study.papers)} papers: ${count(study.retracted)} retracted and ${count(study.controls)} not retracted, from ${count(study.journals)} journals.` : 'The study pairs retracted papers with comparable papers that were not retracted.'} Each retracted paper is matched with up to two papers from the same journal and year, and at least one from the same field and year.</p>
      <p>The same inclusion rules apply to both classes. Nothing is synthetic: every record comes from the sources above.</p></>,
      study && ['Selection details', <><p>Collected on {longDate(m.dataset.built_at)}. The label data runs to {longDate(m.target.label_complete_through)}.</p><ul className="mt-3 space-y-1">{Object.entries(m.dataset.selection_flow).map(([k, v]) => <li key={k} className="flex justify-between gap-4 border-b border-outline-variant/20 py-1"><span className="break-words">{k.replace(/[._]/g, ' ')}</span><span className="tabular-nums">{count(v)}</span></li>)}</ul></>]],
    ['Prediction target and observation window', <>
      <p>{m?.target.statement || 'Given what was known 24 months after publication, will the paper be retracted within the next 36 months?'}</p><Timeline />
      <p>A paper counts as not retracted only if the full 60 months were observed. Papers with less follow-up are left out, because their outcome is not known yet.</p></>],
    ['Feature engineering', <p>Fourteen signals describe the authors, the citation network and the journal. Training and live analysis run the same code, so a signal means the same thing in both.</p>,
      m && ['All 14 signals and their audit', <FeatureAudit features={m.feature_definitions} />]],
    ['Preventing data leakage', <>
      <p>Leakage happens when a model learns from information that would not have been available at prediction time. Every signal is rebuilt as of the observation date. For example, citations are counted from dated citing papers, not from today’s total.</p>
      <p>Some traces remain. Author profiles are corrected over time, and open-access status is known only as it is today.</p></>],
    ['Model training', <><p>Seven model types are tuned with five-fold cross-validation that keeps each matched group together. Filling in missing values, scaling and any resampling happen inside each training fold.</p>
      {m && <p>{m.selection.reason}</p>}</>],
    ['Model evaluation', <>{m && <p>The test set is every study paper from {m.dataset.splits.test.years}, which the model never saw. ROC-AUC was {num(m.headline.roc_auc, 2)} (95% interval {range(m.headline.ci.roc_auc)}), and PR-AUC was {num(m.headline.pr_auc, 2)} against {num(m.headline.prevalence, 2)} for guessing.</p>}
      <p>Further checks cover unseen journals, unseen authors and an independent sample. See Model Analytics for the results.</p></>],
    ['Probability calibration', <>
      <p>Calibration adjusts scores so that they match observed rates. RetractGuard uses Platt scaling, fitted on predictions for papers the model had not seen.</p>
      <p>Calibrated here means calibrated to the study, where {m ? pct(m.calibration.development['Platt scaling'].observed_rate) : 'about a quarter'} of papers were retracted. In the wider literature retraction is far rarer, so the score is a relative indicator and not a probability.</p></>,
      ['Four terms that are easy to confuse', <dl className="space-y-3">{[
        ['Calibration', 'Makes predicted probabilities agree with observed rates in the study.'], ['Risk score', 'The calibrated probability multiplied by 100.'],
        ['Classification threshold', `The cut-off used to compute precision and recall${m ? ` (${num(m.categories.decision_threshold, 2)})` : ''}.`],
        ['Category boundaries', `Where Moderate and High begin${m ? ` (${m.categories.boundaries.moderate_min} and ${m.categories.boundaries.high_min})` : ''}, chosen from observed retraction rates.`],
      ].map(([t, d]) => <div key={t}><dt className="font-medium text-on-surface">{t}</dt><dd>{d}</dd></div>)}</dl>]],
    ['Explaining a score with SHAP', <><p>SHAP divides a prediction among its inputs. A positive contribution raised the score and a negative one lowered it.</p><p>It explains the model, not the world. A signal that raises a score did not necessarily cause anything.</p></>],
    ['Limitations and responsible use', <ul className="list-disc space-y-1.5 pl-5">
      <li>The model misses many retracted papers and flags many sound ones. Always check a result by hand.</li>
      <li>It was trained on papers from 2012 to 2018. Newer papers, and those under 24 months old, fall outside that range.</li>
      <li>Retraction depends on scrutiny. Problems that nobody investigated are not in the data.</li>
      <li>Patterns can reflect a country, field or publisher, and not the quality of the work.</li>
      <li>Do not use a score to accuse anyone, or to decide on hiring, funding or publication.</li></ul>],
  ]
  const slug = (i) => `method-${i + 1}`
  return (
    <div className="lg:grid lg:grid-cols-[13rem_minmax(0,1fr)] lg:gap-14">
      <nav aria-label="On this page" className="hidden lg:block">
        <ol className="sticky top-24 space-y-0.5 text-sm">
          {sections.map(([title], i) => <li key={title}><button type="button" onClick={() => document.getElementById(slug(i)).scrollIntoView()} className="w-full py-1.5 text-left leading-snug text-outline hover:text-on-surface">{title}</button></li>)}
        </ol>
      </nav>
      <div className="max-w-prose">
        <h1 className="text-2xl font-semibold sm:text-3xl">Methodology</h1>
        <p className="mt-3 leading-relaxed text-on-surface-variant">How a score is produced, what it was tested on and where it should not be trusted.</p>
        {sections.map(([title, body, detail], i) => (
          <section key={title} id={slug(i)} className="scroll-mt-20 pt-11">
            <h2 className="text-lg font-semibold">{i + 1}. {title}</h2>
            <div className="mt-3 space-y-3 leading-relaxed text-on-surface-variant">{body}</div>
            {detail && <div className="mt-4"><Disclosure title={detail[0]}><div className="text-sm leading-relaxed text-on-surface-variant">{detail[1]}</div></Disclosure></div>}
          </section>
        ))}
      </div>
    </div>
  )
}
