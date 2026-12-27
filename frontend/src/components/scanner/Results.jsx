import React, { useState } from 'react'
import { Download, ExternalLink } from 'lucide-react'
import { downloadReport } from '../../lib/api'
import { count, dateTime, longDate, num, pct, range } from '../../lib/format'
import { Button, Disclosure, Facts, Notice, Section } from '../ui'

const TONE = { Low: ['bg-tone-low', 'text-tone-low'], Moderate: ['bg-tone-moderate', 'text-tone-moderate'], High: ['bg-tone-high', 'text-raised-text'] }
const RULE = 'mt-12 border-t border-outline-variant/50 pt-10'

function PaperInformation({ meta, input }) {
  const sources = meta.metadata_sources || []
  const verified = meta.retrieval_status === 'complete' ? 'Confirmed in OpenAlex and Crossref'
    : meta.retrieval_status === 'partial' ? `Confirmed in ${sources.find((s) => s === 'OpenAlex' || s === 'Crossref')} only` : 'Not confirmed. Details come from the PDF.'
  const notice = meta.known_retraction_notice
  return (
    <section aria-labelledby="paper-title" className="mt-14">
      <h2 id="paper-title" className="text-xl font-semibold leading-snug sm:text-2xl">{meta.title || 'Untitled document'}</h2>
      <p className="mt-2 leading-relaxed text-on-surface-variant">{meta.authors_display || 'Authors unavailable'}</p>
      {notice && (
        <div className="mt-5">
          <Notice tone="error" title={notice.retraction_nature === 'Retraction' ? 'This paper has been retracted' : `Retraction Watch notice: ${notice.retraction_nature}`}>
            <p>Retraction Watch lists it with the date {longDate(notice.retraction_date)}. This is a recorded fact and is separate from the score below.</p>
          </Notice>
        </div>
      )}
      <div className="mt-6">
        <Facts items={[
          ['Journal', meta.journal], ['Published', meta.publication_date ? longDate(meta.publication_date) : meta.publication_year],
          ['DOI', meta.doi && (
            <a href={`https://doi.org/${meta.doi}`} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1.5 break-all text-primary underline decoration-primary/40 underline-offset-4 hover:decoration-primary">
              {meta.doi}<ExternalLink className="h-3.5 w-3.5 shrink-0" aria-label="(opens in a new tab)" />
            </a>)],
          ['Verification', verified], ['Publisher', meta.publisher], ['Read from', input === 'pdf' ? 'Uploaded PDF' : 'DOI lookup'],
        ]} />
      </div>
    </section>
  )
}

function Scale({ score, limits, level }) {
  const edges = [['Low', 0, limits.moderate_min], ['Moderate', limits.moderate_min, limits.high_min], ['High', limits.high_min, 100]]
  return (
    <div className="mt-6" role="img" aria-label={`Score ${score} on a scale from 0 to 100. Category: ${level}.`}>
      <div className="relative">
        <div className="flex h-2 gap-0.5 overflow-hidden rounded-full">
          {edges.map(([name, from, to]) => <span key={name} style={{ width: `${to - from}%` }} className={`${TONE[name][0]} ${name === level ? 'opacity-90' : 'opacity-25'}`} />)}
        </div>
        <span style={{ left: `${Math.min(99.4, Math.max(0.6, score))}%` }} className="absolute -top-1.5 h-5 w-1 -translate-x-1/2 rounded bg-on-surface ring-2 ring-surface" />
      </div>
      <div className="mt-2 flex text-xs">
        {edges.map(([name, from, to]) => <span key={name} style={{ width: `${to - from}%` }} className={name === level ? 'font-medium text-on-surface' : 'text-outline'}>{name} {from > 0 && <span className="hidden sm:inline">from {from}</span>}</span>)}
      </div>
    </div>
  )
}

function RiskResult({ prediction, completeness, observation }) {
  const evidence = prediction.category_evidence
  const context = prediction.evaluation_context
  return (
    <section aria-labelledby="risk-title" className={RULE}>
      <h2 id="risk-title" className="text-lg font-semibold">Retraction Risk Indicator</h2>
      <p className="mt-4 flex flex-wrap items-baseline gap-x-3">
        <span className="text-5xl font-semibold tabular-nums">{num(prediction.risk_score, 1)}</span>
        <span className="text-outline">out of 100</span>
        <span className={`text-xl font-medium ${TONE[prediction.risk_level][1]}`}>{prediction.risk_level}</span>
      </p>
      <Scale score={prediction.risk_score} limits={prediction.operating_thresholds} level={prediction.risk_level} />
      <p className="mt-6 max-w-prose leading-relaxed text-on-surface-variant">{prediction.guidance}</p>
      <p className="mt-3 max-w-prose text-sm leading-relaxed text-outline">{prediction.disclaimer}</p>
      {!observation.within_validated_range && <div className="mt-6"><Notice title="Outside the range the model was tested on"><p>{observation.note}</p></Notice></div>}
      <div className="mt-8">
        <Facts items={[
          ['Data completeness', `${completeness.available_count} of ${completeness.total_count} signals available. This describes the inputs, not the model’s certainty.`],
          ['Signals measured on', observation.observation_date ? `${longDate(observation.observation_date)}${observation.within_validated_range ? `. ${observation.note}` : ''}` : 'Unavailable'],
          ['Model', prediction.model_name], ['Analysed', dateTime(prediction.prediction_timestamp)],
        ]} />
      </div>
      <div className="mt-6">
        <Disclosure title="What does this category mean in practice?">
          <div className="max-w-prose space-y-3 text-sm leading-relaxed text-on-surface-variant">
            {evidence?.papers ? (
              <p>In the test set, {evidence.retracted} of {evidence.papers} papers in the {prediction.risk_level.toLowerCase()} category were later retracted ({pct(evidence.observed_rate)}, 95% interval {pct(evidence.ci[0])} to {pct(evidence.ci[1])}).</p>
            ) : <p>No test paper fell into this category, so its real retraction rate is unknown.</p>}
            <p>The study deliberately includes far more retracted papers than exist in the literature{context ? `: ${pct(context.prevalence)} of its test papers` : ''}. Real-world rates are much lower in every category, so do not read the score as a probability.</p>
            {context && <p>Across {context.evaluated_on}, the model reached a ROC-AUC of {num(context.roc_auc, 2)} (95% interval {range(context.roc_auc_ci)}). A value of 0.5 is guessing and 1 is perfect.</p>}
          </div>
        </Disclosure>
      </div>
    </section>
  )
}

function Contributions({ factors, unit }) {
  const largest = Math.max(...factors.map((f) => f.abs_contribution), 1e-9)
  return (
    <ul className="divide-y divide-outline-variant/40">
      {factors.map((factor) => {
        const raised = factor.contribution > 0
        const width = `${(50 * factor.abs_contribution) / largest}%`
        return (
          <li key={factor.feature} className="grid gap-x-6 gap-y-2 py-4 sm:grid-cols-[1fr_13rem] sm:items-center">
            <div>
              <p className="text-sm font-medium">{factor.label}</p>
              <p className="mt-0.5 text-sm leading-relaxed text-on-surface-variant">{factor.explanation}</p>
            </div>
            <div className="flex items-center gap-3">
              <span className="relative h-2.5 flex-1" aria-hidden="true">
                <span className="absolute left-1/2 top-[-4px] h-[18px] w-px bg-outline-variant" />
                <span style={{ width, [raised ? 'left' : 'right']: '50%' }} className={`absolute h-full ${raised ? 'rounded-r bg-raised' : 'rounded-l bg-lowered'}`} />
              </span>
              <span className="w-14 text-right text-sm tabular-nums" title={`SHAP contribution in ${unit}`}>
                <span className="sr-only">{raised ? 'Raised' : 'Lowered'} the score by </span>{raised ? '+' : ''}{factor.contribution.toFixed(2)}
              </span>
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function Explanation({ data }) {
  const [all, setAll] = useState(false)
  return (
    <Section title="What influenced this assessment?" intro={data.summary} className={RULE}>
      <div className="flex justify-end gap-5 text-xs text-on-surface-variant" aria-hidden="true">
        <span className="flex items-center gap-2"><span className="h-2 w-4 rounded bg-lowered" />Lowered the score</span>
        <span className="flex items-center gap-2"><span className="h-2 w-4 rounded bg-raised" />Raised the score</span>
      </div>
      <Contributions factors={all ? data.all_factors : data.factors} unit={data.unit} />
      <Button variant="secondary" className="mt-3" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'Show main signals' : `Show all ${data.all_factors.length} signals`}</Button>
      <p className="mt-5 max-w-prose text-sm leading-relaxed text-outline">{data.caveat}</p>
    </Section>
  )
}

function SignalSection({ title, section, children }) {
  const missing = section.items.filter((i) => i.status === 'unavailable').length
  return (
    <Disclosure title={title} summary={missing ? `${missing} unavailable` : 'All available'}>
      {children}
      <dl className="divide-y divide-outline-variant/30">
        {section.items.map((item) => (
          <div key={item.key} className="grid gap-x-6 gap-y-1 py-3.5 sm:grid-cols-[1fr_auto]">
            <dt>
              <span className="text-sm font-medium">{item.label}</span>
              <span className="mt-0.5 block max-w-prose text-sm leading-relaxed text-on-surface-variant">{item.description}</span>
              <span className="mt-0.5 block text-xs leading-relaxed text-outline">{item.note || `Measured at: ${item.measured_at.toLowerCase()}. Source: ${item.source}.`}</span>
            </dt>
            <dd className={`text-sm tabular-nums sm:text-right ${item.status === 'unavailable' ? 'text-outline' : 'font-medium'}`}>{item.display_value}</dd>
          </div>
        ))}
      </dl>
    </Disclosure>
  )
}

function Report({ result }) {
  const [state, setState] = useState({ busy: false, error: '' })
  const save = async () => {
    setState({ busy: true, error: '' })
    try {
      const url = URL.createObjectURL(await downloadReport(result))
      const link = document.createElement('a')
      link.href = url
      link.download = `retractguard_report_${(result.paper_metadata.doi || 'document').replace(/[^\w.-]/g, '_')}.pdf`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      setState({ busy: false, error: '' })
    } catch (error) {
      setState({ busy: false, error: error.message })
    }
  }
  return (
    <Section title="Report" intro="A PDF with the paper’s details, the score, its explanation, every signal and the limitations." className={RULE}>
      <Button icon={Download} busy={state.busy} onClick={save}>Download PDF report</Button>
      {state.error && <p role="alert" className="mt-3 text-sm text-raised-text">{state.error}</p>}
    </Section>
  )
}

export default function Results({ result }) {
  const { paper_metadata: meta, prediction, data_completeness: completeness, explanations, signals, observation } = result
  const { author_signals: authors, citation_network: network, journal_metadata: journal } = signals
  const context = 'mb-2 max-w-prose text-sm leading-relaxed text-on-surface-variant'
  return (
    <article>
      <PaperInformation meta={meta} input={result.input_mode} />
      <RiskResult prediction={prediction} completeness={completeness} observation={observation} />
      <Explanation data={explanations} />
      <Section title="Technical signals" intro="Every input the model received, with its source." className={RULE}>
        <SignalSection title="Author Signals" section={authors}>
          {authors.authors_truncated && <p className={context}>For large teams, only the first nine authors and the last author are looked up.</p>}
        </SignalSection>
        <SignalSection title="Citation Network" section={network}>
          {network.latest_window && <p className={context}>Latest window: {longDate(network.latest_window.start)} to {longDate(network.latest_window.end)}. Previous window: the 12 months before that.</p>}
        </SignalSection>
        <SignalSection title="Journal & Publication Metadata" section={journal}>
          {journal.prior_journal_works != null && <p className={context}>{journal.journal_name}: {count(journal.prior_journal_retractions)} retractions among {count(journal.prior_journal_works)} earlier papers.</p>}
        </SignalSection>
      </Section>
      <Report result={result} />
    </article>
  )
}
