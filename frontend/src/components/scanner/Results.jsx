import React, { useState } from 'react'
import { Download, ExternalLink } from 'lucide-react'
import { downloadReport } from '../../lib/api'
import { contribution, count, dateTime, longDate, num, pct, range, shapUnit } from '../../lib/format'
import { ContributionChart, RiskGauge } from '../charts/charts'
import { Button, Card, Disclosure, Facts, Notice, RiskLevel } from '../ui'

function PaperInformation({ meta, input }) {
  const sources = meta.metadata_sources || []
  const verified = meta.retrieval_status === 'complete' ? 'Confirmed in OpenAlex and Crossref'
    : meta.retrieval_status === 'partial' ? `Confirmed in ${sources.find((s) => s === 'OpenAlex' || s === 'Crossref')} only` : 'Not confirmed. Details come from the PDF.'
  const notice = meta.known_retraction_notice
  return (
    <Card aria-labelledby="paper-title">
      <h2 id="paper-title" className="text-xl font-semibold leading-snug sm:text-2xl">{meta.title || 'Untitled document'}</h2>
      <p className="mt-2 text-sm leading-relaxed text-on-surface-variant">{meta.authors_display || 'Authors unavailable'}</p>
      {notice && (
        <div className="mt-5">
          <Notice tone="error" title={notice.retraction_nature === 'Retraction' ? 'This paper has been retracted' : `Retraction Watch notice: ${notice.retraction_nature}`}>
            <p>Retraction Watch lists it with the date {longDate(notice.retraction_date)}. This is a recorded fact, separate from the model.</p>
          </Notice>
        </div>
      )}
      {!notice && meta.openalex_is_retracted_flag && (
        <div className="mt-5"><Notice tone="error" title="OpenAlex marks this paper as retracted"><p>Retraction Watch has no matching record.</p></Notice></div>
      )}
      <div className="mt-5 border-t border-line pt-5">
        <Facts className="grid-cols-1 sm:grid-cols-3" items={[
          ['Journal', meta.journal], ['Published', meta.publication_date ? longDate(meta.publication_date) : meta.publication_year],
          ['DOI', meta.doi && (
            <a href={`https://doi.org/${meta.doi}`} target="_blank" rel="noreferrer" className="break-all text-primary underline decoration-primary/40 underline-offset-4 hover:decoration-primary">
              {meta.doi}<ExternalLink className="ml-1.5 inline h-3.5 w-3.5" aria-label="(opens in a new tab)" />
            </a>)],
          ['Verification', verified], ['Publisher', meta.publisher], ['Read from', input === 'pdf' ? 'Uploaded PDF' : 'DOI lookup'],
        ]} />
      </div>
    </Card>
  )
}

/** Whether the model applies to this paper, before any number is shown. */
function Eligibility({ eligibility }) {
  const { score_mode: mode, label, summary, reasons, study_role: role } = eligibility
  return (
    <Notice tone={mode === 'full' ? 'info' : 'warning'} title={`${mode === 'withheld' ? 'Not scored' : mode === 'exploratory' ? 'Exploratory score' : 'Eligibility'}: ${label.toLowerCase()}`}>
      <p>{summary}</p>
      {reasons.length === 1 ? <p className="mt-1.5">{reasons[0].text}</p>
        : reasons.length > 1 && <ul className="mt-1.5 list-disc space-y-1 pl-4">{reasons.map((r) => <li key={r.code}>{r.text}</li>)}</ul>}
      {reasons.some((r) => r.code === 'unknown_date') && <p className="mt-1.5">If you have the PDF, upload it and enter the publication date there.</p>}
      {role && <p className="mt-1.5">{role.text}</p>}
    </Notice>
  )
}

function Completeness({ completeness }) {
  const { available_count: available, total_count: total } = completeness
  return (
    <div>
      <div className="flex justify-between gap-4 text-sm"><span className="text-outline">Data completeness</span><span>{available} of {total} signals available</span></div>
      <div className="mt-2 flex gap-1" aria-hidden="true">
        {Array.from({ length: total }, (_, i) => <span key={i} className={`h-1.5 flex-1 rounded-full ${i < available ? 'bg-primary' : 'bg-surface-container-highest'}`} />)}
      </div>
      <p className="mt-2 text-xs text-outline">This describes the inputs, not the model’s certainty.</p>
    </div>
  )
}

function NotScored({ eligibility, prediction, completeness }) {
  return (
    <Card title="Retraction Risk Indicator">
      <Eligibility eligibility={eligibility} />
      <div className="mt-6"><Completeness completeness={completeness} /></div>
      <p className="mt-5 text-sm leading-relaxed text-outline">{prediction.disclaimer}</p>
    </Card>
  )
}

function RiskResult({ prediction, completeness, observation, eligibility }) {
  const evidence = prediction.category_evidence
  const context = prediction.evaluation_context
  const level = prediction.risk_level
  const limits = prediction.operating_thresholds
  return (
    <Card title="Retraction Risk Indicator">
      <div className="mb-8"><Eligibility eligibility={eligibility} /></div>
      <div className="grid gap-8 sm:grid-cols-[220px_minmax(0,1fr)] sm:items-center">
        <div className="text-center">
          <RiskGauge score={prediction.risk_score} level={level} limits={limits} />
          {level ? <RiskLevel level={level} className="-mt-3 text-lg" /> : <p className="-mt-3 text-lg font-semibold text-on-surface-variant">No category</p>}
          {level && <p className="mt-1 text-xs text-outline">Moderate starts at {limits.moderate_min}, High at {limits.high_min}</p>}
        </div>
        <div>
          {level && <p className="mb-3 leading-relaxed">{prediction.guidance}</p>}
          <p className="text-sm leading-relaxed text-outline">{prediction.disclaimer}</p>
          <div className="mt-6"><Completeness completeness={completeness} /></div>
          <div className="mt-6">
            <Facts items={[
              ['Signals measured on', longDate(observation.observation_date)], ['Analysed', dateTime(prediction.prediction_timestamp)],
              ['Model', prediction.model_name], ['Model version', prediction.model_trained_at ? `${prediction.app_version}, trained ${longDate(prediction.model_trained_at)}` : prediction.app_version],
            ]} />
          </div>
        </div>
      </div>
      <p className="prose-text mt-6">{observation.note}</p>
      {level && <div className="mt-4 border-t border-line pt-1">
        <Disclosure title="What does this category mean in practice?">
          <div className="prose-text space-y-3">
            {evidence?.papers ? (
              <p>In the test set, {evidence.retracted} of {evidence.papers} papers in the {level.toLowerCase()} category were later retracted ({pct(evidence.observed_rate)}, 95% interval {pct(evidence.ci[0])} to {pct(evidence.ci[1])}).</p>
            ) : <p>No test paper fell into this category, so its real retraction rate is unknown.</p>}
            <p>The study deliberately includes far more retracted papers than exist in the literature{context ? `: ${pct(context.prevalence)} of its test papers` : ''}. These rates describe the study only. The real-world rate for each category has not been measured, so do not read the score as a probability.</p>
            {context && <p>Across {context.evaluated_on}, the model reached a ROC-AUC of {num(context.roc_auc, 2)} (95% interval {range(context.roc_auc_ci)}). A value of 0.5 is guessing and 1 is perfect.</p>}
          </div>
        </Disclosure>
      </div>}
    </Card>
  )
}

function Explanation({ data, score }) {
  const [all, setAll] = useState(false)
  const points = data.unit === 'probability'
  return (
    <Card title="What influenced this assessment?" intro={data.summary}>
      <div className="mb-1 flex flex-wrap gap-x-5 gap-y-1 text-xs text-on-surface-variant sm:justify-end" aria-hidden="true">
        <span className="flex items-center gap-2"><span className="h-2 w-4 rounded bg-lowered" />Lowered the score</span>
        <span className="flex items-center gap-2"><span className="h-2 w-4 rounded bg-raised" />Raised the score</span>
        <span className="text-outline">in {shapUnit(data.unit)}</span>
      </div>
      <ContributionChart factors={all ? data.all_factors : data.factors} unit={data.unit} />
      <Button variant="secondary" className="mt-3" aria-expanded={all} onClick={() => setAll(!all)}>{all ? 'Show main signals' : `Show all ${data.all_factors.length} signals`}</Button>
      {points && data.model_output != null && (
        <p className="prose-text mt-5">
          How it adds up: an average paper starts at {contribution(data.base_value, data.unit).replace('+', '')}. All signals together move this one to {contribution(data.model_output, data.unit).replace('+', '')}. Calibration then turns that into the score of {num(score, 1)}.
        </p>
      )}
      <p className="mt-3 max-w-prose text-sm leading-relaxed text-outline">{data.caveat}</p>
    </Card>
  )
}

function SignalSection({ title, section, children }) {
  const missing = section.items.filter((i) => i.status === 'unavailable').length
  return (
    <Disclosure title={title} summary={missing ? `${section.items.length} signals, ${missing} unavailable` : `${section.items.length} signals`}>
      {children}
      <dl className="grid gap-3 sm:grid-cols-2">
        {section.items.map((item) => {
          const gone = item.status === 'unavailable'
          return (
            <div key={item.key} className={`rounded-lg border px-4 py-3.5 ${gone ? 'border-dashed border-outline-variant' : 'border-line bg-surface'}`}>
              <dt className="flex items-start justify-between gap-4">
                <span className="text-sm font-medium">{item.label}</span>
                <span className={`shrink-0 text-right tabular-nums ${gone ? 'text-sm text-outline' : 'text-lg font-semibold leading-tight'}`}>{item.display_value}</span>
              </dt>
              <dd className="mt-1.5 text-sm leading-relaxed text-on-surface-variant">
                {item.description}
                {item.note && <span className="mt-1 block text-xs leading-relaxed text-on-surface-variant">{item.note}</span>}
                <span className="mt-1 block text-xs leading-relaxed text-outline">{`Measured at: ${item.measured_at.toLowerCase()}. Source: ${item.source}.`}</span>
              </dd>
            </div>
          )
        })}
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
    <Card title="Report" intro="A PDF with the paper’s details, the score, its explanation, every signal and the limitations."
      action={<Button icon={Download} busy={state.busy} onClick={save}>Download PDF report</Button>}>
      {state.error && <p role="alert" className="text-sm text-raised-text">{state.error}</p>}
    </Card>
  )
}

export default function Results({ result }) {
  const { paper_metadata: meta, prediction, data_completeness: completeness, explanations, signals, observation, eligibility } = result
  const { author_signals: authors, citation_network: network, journal_metadata: journal } = signals
  const context = 'prose-text mb-4'
  return (
    <article className="rise mt-6 space-y-6">
      <PaperInformation meta={meta} input={result.input_mode} />
      {eligibility.score_mode === 'withheld'
        ? <NotScored eligibility={eligibility} prediction={prediction} completeness={completeness} />
        : <RiskResult prediction={prediction} completeness={completeness} observation={observation} eligibility={eligibility} />}
      {explanations && <Explanation data={explanations} score={prediction.risk_score} />}
      <Card title="Technical signals" intro="The 14 inputs of the model, each with its source. A dashed box means the value is unavailable, which is not the same as zero.">
        <div className="-mt-2">
          <SignalSection title="Author Signals" section={authors}>
            {authors.authors_truncated && <p className={context}>For large teams, only the first nine authors and the last author are looked up.</p>}
          </SignalSection>
          <SignalSection title="Citation Network" section={network}>
            {network.latest_window && <p className={context}>Latest window: {longDate(network.latest_window.start)} to {longDate(network.latest_window.end)}. Previous window: the 12 months before that.</p>}
          </SignalSection>
          <SignalSection title="Journal & Publication Metadata" section={journal}>
            {journal.prior_journal_works != null && <p className={context}>{journal.journal_name}: {count(journal.prior_journal_retractions)} retractions among {count(journal.prior_journal_works)} earlier papers.</p>}
          </SignalSection>
        </div>
      </Card>
      <Report result={result} />
    </article>
  )
}
