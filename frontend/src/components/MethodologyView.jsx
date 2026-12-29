import React, { useEffect, useState } from 'react'
import { count, longDate, num, oneIn, pct, range } from '../lib/format'
import { DataTable, Disclosure } from './ui'

function Timeline() {
  const point = (title, month, align) => <div className={align}><p className="text-sm font-medium text-on-surface">{title}</p><p className="text-xs text-outline">{month}</p></div>
  return (
    <div className="card !mt-6 p-5" role="group" aria-label="Timeline of one paper">
      <div className="grid grid-cols-[2fr_3fr]">
        {point('Publication', 'Month 0', '')}
        <div className="flex justify-between">{point('Observation', 'Month 24', '')}{point('Outcome', 'Month 60', 'text-right')}</div>
      </div>
      <div className="mt-3 grid grid-cols-[2fr_3fr] gap-1" aria-hidden="true"><span className="h-1.5 rounded-l-full bg-lowered" /><span className="h-1.5 rounded-r-full bg-raised" /></div>
      <div className="mt-2 grid grid-cols-[2fr_3fr] gap-1 text-sm leading-snug text-on-surface-variant"><span className="pr-3">Signals are collected</span><span>Was it retracted in this window?</span></div>
    </div>
  )
}

const FLOW = [
  ['Paper input', 'A DOI, or a PDF whose DOI is read and confirmed'],
  ['Metadata retrieval', 'OpenAlex, Crossref, PubMed and Retraction Watch'],
  ['Feature engineering', '14 signals as they stood at month 24'],
  ['Model inference', 'The trained model gives a raw output'],
  ['Calibration', 'The output is matched to observed study rates'],
  ['SHAP explanation', 'The output is divided among the signals'],
  ['Screening report', 'Score, category, reasons and limits'],
]

/** Vertical on phones, and two connected rows on wider screens. */
function Pipeline() {
  return (
    <ol className="card !mt-6 grid gap-x-3 gap-y-0 p-5 sm:grid-cols-4 sm:gap-y-6">
      {FLOW.map(([name, text], i) => (
        <li key={name} className="relative flex gap-3 pb-5 last:pb-0 sm:block sm:pb-0">
          {i < FLOW.length - 1 && <span aria-hidden="true" className={`absolute bg-outline-variant max-sm:bottom-0 max-sm:left-[13px] max-sm:top-7 max-sm:w-px sm:left-9 sm:right-0 sm:top-[13px] sm:h-px`} />}
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-primary/50 bg-primary/10 text-xs font-semibold tabular-nums text-primary">{i + 1}</span>
          <span className="block text-sm sm:mt-3 sm:pr-3"><span className="font-medium text-on-surface">{name}</span><span className="mt-0.5 block leading-relaxed text-outline">{text}</span></span>
        </li>
      ))}
    </ol>
  )
}

function FeatureAudit({ features }) {
  const risk = (f) => f.leakage_risk.split('.')[0]
  return (
    <>
      <DataTable caption="The 14 signals" head={['Signal', 'Measured at', 'Leakage risk']} rows={features.map((f) => [f.label, f.measured_at, risk(f)])} />
      <div className="mt-6">
        {features.map((f) => (
          <Disclosure key={f.feature} title={f.label} summary={f.source_name}>
            <dl className="space-y-2.5">
              {[['Name in the data', <code key="c" className="break-all text-xs">{f.feature}</code>], ['Calculation', f.calculation], ['Can the historical value be recovered?', f.historical_availability], ['Leakage risk', f.leakage_risk], ['Missing values', f.missing_handling]].map(([t, d]) => (
                <div key={t}><dt className="text-outline">{t}</dt><dd className="text-on-surface">{d}</dd></div>
              ))}
            </dl>
          </Disclosure>
        ))}
      </div>
    </>
  )
}

/** The section currently under the header, for the side navigation. */
function useCurrentSection(total) {
  const [current, setCurrent] = useState(0)
  useEffect(() => {
    const onScroll = () => {
      let found = 0
      for (let i = 0; i < total; i += 1) if (document.getElementById(slug(i))?.getBoundingClientRect().top < 140) found = i
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) found = total - 1
      setCurrent(found)
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [total])
  return current
}
const slug = (i) => `method-${i + 1}`

export default function MethodologyView({ metrics: m }) {
  const study = m?.dataset.study
  const adjust = m?.calibration.prevalence_adjustment
  const validation = (name) => m?.validation.find((v) => v.name === name)
  const matured = validation('Later papers, matured labels')
  const sections = [
    ['What RetractGuard does', <>
      <p>RetractGuard compares a paper’s publication record with those of papers that were later retracted, and reports how similar it is. It helps people decide which papers deserve a closer look.</p>
      <p>It does not read the paper, detect misconduct or decide whether research is sound. Papers are also retracted for honest mistakes.</p></>],
    ['How screening works', <><p>Each analysis follows the same steps. If a source has no data for a signal, the signal is shown as unavailable.</p><Pipeline />
      <p>The model answers one question: of the journal articles published from 2012 to 2018 and not yet retracted at 24 months, which were retracted in the next 36? Papers are therefore checked before they are scored.</p>
      <ul className="list-disc space-y-1.5 pl-5">
        <li><span className="font-medium text-on-surface">Score and category:</span> journal articles from 2012 to 2018 that meet the study’s criteria and have at least 13 of the 14 signals.</li>
        <li><span className="font-medium text-on-surface">Exploratory score, no category:</span> papers from other years, with fewer than five listed references, with a placeholder date, or with 7 to 12 signals.</li>
        <li><span className="font-medium text-on-surface">No score:</span> papers under 24 months old, with an unknown date, already retracted by month 24, that are not research articles, or with fewer than 7 signals.</li>
      </ul></>],
    ['Data sources', <ul className="list-disc space-y-1.5 pl-5">
      <li>Retraction Watch: which papers were retracted, when and why.</li><li>OpenAlex: authors, citations, references and journals.</li>
      <li>Crossref: DOI records and editorial dates.</li><li>PubMed: received and accepted dates that Crossref lacks.</li></ul>],
    ['Dataset construction', <>
      <p>{study ? `The study has ${count(study.papers)} papers: ${count(study.retracted)} retracted and ${count(study.controls)} not retracted, from ${count(study.journals)} journals.` : 'The study pairs retracted papers with comparable papers that were not retracted.'} Each retracted paper is matched with up to two papers from the same journal and year, and at least one from the same field and year.</p>
      <p>The same inclusion rules apply to both classes. Nothing is synthetic: every record comes from the sources above.</p></>,
      study && ['Selection details', <><p>Collected on {longDate(m.dataset.built_at)}. The label data is trusted up to {longDate(m.target.label_complete_through)}.</p><ul className="mt-3 space-y-1">{Object.entries(m.dataset.selection_flow).map(([k, v]) => <li key={k} className="flex justify-between gap-4 border-b border-line py-1"><span className="break-words">{k.replace(/[._]/g, ' ')}</span><span className="tabular-nums">{count(v)}</span></li>)}</ul></>]],
    ['Prediction target and observation window', <>
      <p>{m?.target.statement || 'Given what was known 24 months after publication, will the paper be retracted within the next 36 months?'}</p><Timeline />
      <p>A paper counts as not retracted only if the full 60 months were observed. Papers with less follow-up are left out, because their outcome is not known yet.</p></>],
    ['Feature engineering', <p>Fourteen signals describe the authors, the citation network and the journal. Training and live analysis run the same code, so a signal means the same thing in both.</p>,
      m && ['All 14 signals and their audit', <FeatureAudit features={m.feature_definitions} />]],
    ['Preventing data leakage', <>
      <p>Leakage happens when a model learns from information that would not have been available at prediction time. Signals are rebuilt from dated records as of the observation date. For example, citations are counted from dated citing papers, not from today’s total.</p>
      <p>This reduces leakage but cannot rule it out. The databases are read as they are today, so three traces remain:</p>
      <ul className="list-disc space-y-1.5 pl-5">
        <li>Author profiles are merged and corrected over time, which changes past publication counts.</li>
        <li>Records added late can carry earlier dates, which changes past citation counts.</li>
        <li>Only today’s open-access status exists. Free-to-read copies without a licence are ignored, because publishers often open retracted papers.</li>
      </ul></>],
    ['Model training', <><p>Seven model types are tuned with five-fold cross-validation that keeps each matched group together. Filling in missing values, scaling and any resampling happen inside each training fold.</p>
      {m && <p>{m.selection.reason}</p>}</>],
    ['Model evaluation', <>{m && <p>The test set is every study paper from {m.dataset.splits.test.years}, which was never used for training or selection. ROC-AUC was {num(m.headline.roc_auc, 2)} (95% interval {range(m.headline.ci.roc_auc)}), and PR-AUC was {num(m.headline.pr_auc, 2)} against {num(m.headline.prevalence, 2)} for guessing.</p>}
      {matured && <p>Some training outcomes were not yet known when the test papers were observed. With training limited to outcomes known at that time, ROC-AUC falls to {num(matured.roc_auc, 2)} ({range(matured.ci.roc_auc)}). That is the fairer guide to real use.</p>}
      <p>One caveat: a rehearsal on incomplete data had already scored the test and external papers before the final run, and the rule for handling class imbalance was changed afterwards. Models were always chosen on development papers, but these results are not a fully blind test.</p>
      <p>Further checks cover unseen journals, unseen authors and a separately collected sample. See Model Analytics for the results.</p></>],
    ['Probability calibration', <>
      <p>Calibration adjusts scores so that they match observed rates. RetractGuard uses Platt scaling, fitted on predictions for papers the model had not seen.</p>
      <p>Calibrated here means calibrated to the study, where {m ? pct(m.calibration.development['Platt scaling'].observed_rate) : 'a quarter'} of papers were retracted. In the wider literature the share is about {adjust ? `${pct(adjust.rate, 3)}, or ${oneIn(adjust.rate)}` : '0.025%'}. The score is therefore a relative indicator and not a probability of retraction.</p></>,
      ['Terms that are easy to confuse', <dl className="space-y-3">{[
        ['Model output', 'What the model produces before calibration.'],
        ['Study probability', 'The calibrated output. It matches observed rates among study papers only.'], ['Risk score', 'The study probability multiplied by 100.'],
        ['Real-world probability', 'The chance that an ordinary paper is later retracted. It is far lower than the score suggests, and RetractGuard does not claim to measure it.'],
        ['Observed prevalence', 'The share of papers that were retracted in a given group.'],
        ['Cut-off', `The value used to compute precision and recall${m ? ` (${num(m.categories.decision_threshold, 3)})` : ''}.`],
        ['Category boundaries', `Where Moderate and High begin${m ? ` (${m.categories.boundaries.moderate_min} and ${m.categories.boundaries.high_min})` : ''}, chosen from observed retraction rates in development papers.`],
      ].map(([t, d]) => <div key={t}><dt className="font-medium text-on-surface">{t}</dt><dd>{d}</dd></div>)}</dl>]],
    ['Explaining a score with SHAP', <><p>SHAP divides a prediction among its inputs. A positive contribution raised the score and a negative one lowered it. Contributions start from the model’s average output and add up to its output for this paper, before calibration.</p><p>SHAP explains the model, not the world. A signal that raises a score did not necessarily cause anything.</p></>],
    ['Limitations and responsible use', <ul className="list-disc space-y-1.5 pl-5">
      <li>The model misses some retracted papers and raises many false alarms{m && `: in the test set, ${pct(1 - m.headline.precision)} of flagged papers were not retracted`}. Always check a result by hand.</li>
      <li>It was trained on papers from 2012 to 2017. Papers from other years get no category, and papers under 24 months old get no score.</li>
      <li>Retraction depends on scrutiny. Problems that nobody investigated are not in the data.</li>
      <li>Patterns can reflect a country, field or publisher, and not the quality of the work.</li>
      <li>Do not use a score to accuse anyone, or to decide on hiring, funding or publication.</li></ul>],
  ]
  const current = useCurrentSection(sections.length)
  return (
    <div className="lg:grid lg:grid-cols-[14rem_minmax(0,1fr)] lg:gap-14">
      <nav aria-label="On this page" className="hidden lg:block">
        <ol className="sticky top-24 text-sm">
          {sections.map(([title], i) => (
            <li key={title}><button type="button" aria-current={i === current ? 'true' : undefined} onClick={() => document.getElementById(slug(i)).scrollIntoView()}
              className={`w-full border-l py-1.5 pl-4 text-left leading-snug transition-colors ${i === current ? 'border-primary text-on-surface' : 'border-line text-outline hover:text-on-surface'}`}>{title}</button></li>
          ))}
        </ol>
      </nav>
      <div className="max-w-3xl">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Methodology</h1>
        <p className="mt-3 leading-relaxed text-on-surface-variant">How a score is produced, what it was tested on and where it should not be trusted.</p>
        {sections.map(([title, body, detail], i) => (
          <section key={title} id={slug(i)} className="scroll-mt-20 pt-11">
            <h2 className="text-lg font-semibold">{i + 1}. {title}</h2>
            <div className="mt-3 space-y-3 leading-relaxed text-on-surface-variant">{body}</div>
            {detail && <div className="card mt-5 px-5"><Disclosure title={detail[0]}><div className="text-sm leading-relaxed text-on-surface-variant">{detail[1]}</div></Disclosure></div>}
          </section>
        ))}
      </div>
    </div>
  )
}
