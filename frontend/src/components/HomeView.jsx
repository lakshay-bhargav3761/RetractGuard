import React from 'react'
import { ArrowRight, BarChart3, Database, FileSearch, FileText, Gauge, Layers, Sigma, Waypoints } from 'lucide-react'
import HeroPreview from './home/HeroPreview'
import Performance from './home/Performance'
import { ButtonLink } from './ui'

const STEPS = [
  [FileSearch, 'Identify the paper', 'Enter a DOI or upload a research paper PDF.'],
  [Database, 'Retrieve scholarly data', 'Collect author, journal, citation and publication metadata from scholarly sources.'],
  [Sigma, 'Analyse 14 signals', 'Process the available signals using the trained and calibrated Random Forest model.'],
  [Gauge, 'Understand the assessment', 'Explore the screening score, risk category and SHAP-based explanations.'],
]
const CAPABILITIES = [
  [Waypoints, 'Explainable Machine Learning', 'Understand which scholarly signals influenced the model’s assessment through SHAP-based explanations.', 'scanner', 'Analyse a paper'],
  [Layers, '14 Scholarly Signals', 'Analyse author history, citation activity, collaboration networks and journal characteristics.', 'methodology', 'Read the methodology'],
  [BarChart3, 'Model Validation', 'Explore model comparisons, ROC-AUC, PR-AUC, calibration and independent evaluation results.', 'analytics', 'See the results'],
  [FileText, 'Detailed Analysis Reports', 'Generate downloadable reports containing paper information, screening results and feature explanations.', 'scanner', 'Create a report'],
]
// Column widths follow the number of signals in each group: 4, 7 and 3.
const GROUPS = [
  ['Author Signals', 4, ['Number of authors', 'Previous publication history', 'Earlier author retractions']],
  ['Citation Network', 7, ['Citation activity', 'Self-citation share', 'Collaboration network structure']],
  ['Journal and Publication', 3, ['Journal retraction history', 'Editorial review time', 'Open-access status']],
]
const PRINCIPLES = [
  ['An indicator, not a verdict', 'RetractGuard provides a statistical screening indicator.'],
  ['A high score is not misconduct', 'Papers are also retracted for honest mistakes, and many flagged papers never are.'],
  ['A low score is not a guarantee', 'It says nothing about whether the research is reliable.'],
  ['Missing data matters', 'Gaps in the record can affect an assessment, so they are always shown.'],
  ['People decide', 'Human review is necessary before anyone acts on a result.'],
  ['Explanations are not causes', 'SHAP describes how the model behaves, not why papers are retracted.'],
]

const Arrow = () => <ArrowRight className="h-4 w-4" aria-hidden="true" />

function Section({ id, title, intro, children }) {
  return (
    <section aria-labelledby={id} className="settle pt-20 sm:pt-28">
      <h2 id={id} className="max-w-2xl text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h2>
      {intro && <p className="mt-3 max-w-2xl leading-relaxed text-on-surface-variant">{intro}</p>}
      <div className="mt-9">{children}</div>
    </section>
  )
}

function Hero() {
  return (
    <section aria-labelledby="hero" className="grid items-center gap-12 pt-4 lg:min-h-[34rem] lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] lg:gap-14 lg:pt-0">
      <div>
        <h1 id="hero" className="text-4xl font-semibold leading-[1.1] tracking-tight sm:text-5xl">Understand Research Retraction Risk. <span className="block">Before It Goes Unnoticed.</span></h1>
        <p className="mt-6 max-w-xl text-base leading-relaxed text-on-surface-variant sm:text-lg sm:leading-relaxed">
          An explainable machine-learning platform that analyses scholarly publication patterns, citation networks and author signals to help identify papers deserving closer review.
        </p>
        <div className="mt-8 flex flex-col gap-3 sm:flex-row">
          <ButtonLink href="#scanner" className="px-6">Get Started<Arrow /></ButtonLink>
          <ButtonLink href="#analytics" variant="secondary" className="px-6">Explore Model Analytics</ButtonLink>
        </div>
        <p className="mt-5 max-w-md text-sm leading-relaxed text-outline">Statistical screening indicator. Not proof of misconduct or a prediction guarantee.</p>
      </div>
      <HeroPreview />
    </section>
  )
}

/** The question the model answers, drawn to scale: 24 months observed, then 36 predicted. */
function Question() {
  return (
    <figure className="card p-5 sm:p-6">
      <figcaption className="text-base font-semibold">The question behind every score</figcaption>
      <p className="prose-text mt-1">Given a paper’s record 24 months after publication, does it resemble papers that were retracted in the following 36 months?</p>
      <div className="mt-6 grid grid-cols-[2fr_3fr] gap-1 text-xs sm:text-sm">
        <span className="h-2.5 rounded-l-full bg-primary" aria-hidden="true" /><span className="h-2.5 rounded-r-full border border-primary/50 bg-primary/15" aria-hidden="true" />
        <span className="pr-2 pt-2"><span className="block font-medium">24 months observed</span><span className="text-outline">From publication</span></span>
        <span className="pt-2"><span className="block font-medium">36 months assessed</span><span className="text-outline">Was the paper retracted?</span></span>
      </div>
      <p className="mt-5 border-t border-line pt-4 text-sm leading-relaxed text-outline">Risk categories are given for journal articles from 2012 to 2018, the period studied. Other years get an exploratory score, and papers under 24 months old get none.</p>
    </figure>
  )
}

function Workflow() {
  return (
    <ol className="grid lg:grid-cols-4 lg:gap-6">
      {STEPS.map(([Icon, title, text], i) => (
        <li key={title} className="relative flex gap-5 pb-9 last:pb-0 lg:block lg:pb-0">
          {i < STEPS.length - 1 && <span aria-hidden="true" className="absolute bg-outline-variant max-lg:bottom-0 max-lg:left-[21px] max-lg:top-11 max-lg:w-px lg:-right-6 lg:left-11 lg:top-[21px] lg:h-px" />}
          <span className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-primary/40 bg-surface-container"><Icon className="h-5 w-5 text-primary" aria-hidden="true" /></span>
          <div className="lg:mt-5 lg:pr-4">
            <h3 className="font-medium">{i + 1}. {title}</h3>
            <p className="mt-1.5 text-sm leading-relaxed text-on-surface-variant">{text}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

function Capabilities() {
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {CAPABILITIES.map(([Icon, title, text, page, action]) => (
        <li key={title}>
          <a href={`#${page}`} className="card group flex h-full flex-col p-5 transition-colors hover:border-primary/50 hover:bg-surface-container-low">
            <Icon className="h-5 w-5 text-primary" aria-hidden="true" />
            <h3 className="mt-4 font-medium">{title}</h3>
            <p className="mt-2 flex-1 text-sm leading-relaxed text-on-surface-variant">{text}</p>
            <span className="mt-5 flex items-center gap-1.5 text-sm text-primary">{action}<ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-1" aria-hidden="true" /></span>
          </a>
        </li>
      ))}
    </ul>
  )
}

function Signals() {
  return (
    <>
      <ul className="grid gap-x-3 gap-y-9 lg:grid-cols-[4fr_7fr_3.4fr]">
        {GROUPS.map(([name, total, examples]) => (
          <li key={name} className="group">
            <div aria-hidden="true" className="flex gap-1.5 max-lg:max-w-md">{Array.from({ length: total }, (_, i) => <span key={i} className="h-9 flex-1 rounded border border-primary/40 bg-primary/15 transition-colors group-hover:bg-primary/40 max-lg:max-w-12" />)}</div>
            <h3 className="mt-4 font-medium">{name}</h3>
            <p className="text-sm text-outline">{total} signals</p>
            <ul className="mt-3 space-y-1.5 text-sm text-on-surface-variant">{examples.map((e) => <li key={e}>{e}</li>)}</ul>
          </li>
        ))}
      </ul>
      <ButtonLink href="#methodology" variant="secondary" className="mt-9">See all 14 definitions<Arrow /></ButtonLink>
    </>
  )
}

function Responsible() {
  return (
    <section aria-labelledby="responsible" className="settle mt-20 grid gap-8 rounded-xl border-l-2 border-tone-moderate bg-surface-container-low px-5 py-8 sm:mt-28 sm:px-8 sm:py-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:gap-12">
      <div>
        <h2 id="responsible" className="text-2xl font-semibold tracking-tight">Responsible Screening, Not Automated Judgement</h2>
        <p className="mt-3 text-sm leading-relaxed text-on-surface-variant">Research integrity affects real people. A result is a reason to look closer, never a conclusion.</p>
      </div>
      <dl className="grid gap-x-10 gap-y-6 sm:grid-cols-2">
        {PRINCIPLES.map(([title, text]) => <div key={title}><dt className="font-medium">{title}</dt><dd className="mt-1 text-sm leading-relaxed text-on-surface-variant">{text}</dd></div>)}
      </dl>
    </section>
  )
}

export default function HomeView({ metrics, onRetry }) {
  return (
    <>
      <Hero />
      <section aria-labelledby="overview" className="settle grid gap-9 pt-20 sm:pt-28 lg:grid-cols-2 lg:items-center lg:gap-14">
        <div>
          <h2 id="overview" className="text-2xl font-semibold tracking-tight sm:text-3xl">Research Integrity Screening, Powered by Explainable ML</h2>
          <p className="mt-4 leading-relaxed text-on-surface-variant">
            Research papers can continue to influence academic literature long after publication, even when they are eventually retracted. RetractGuard analyses historical
            scholarly metadata and publication patterns to provide a statistical screening indicator that helps users decide which papers deserve closer manual examination.
          </p>
        </div>
        <Question />
      </section>
      <Section id="workflow" title="How RetractGuard Works"><Workflow /></Section>
      <Section id="capabilities" title="Key Capabilities"><Capabilities /></Section>
      <Section id="performance" title="Built on Measured Machine Learning Performance" intro="Every figure below comes from the saved evaluation of the released model."><Performance metrics={metrics} onRetry={onRetry} /></Section>
      <Section id="signals" title="What Does RetractGuard Analyse?" intro="Fourteen signals in three groups, all taken from public scholarly records."><Signals /></Section>
      <Responsible />
      <section aria-labelledby="start" className="settle card mt-20 flex flex-col items-start justify-between gap-7 border-primary/30 bg-gradient-to-br from-primary/10 to-transparent px-5 py-9 sm:mt-28 sm:px-10 sm:py-12 lg:flex-row lg:items-center">
        <div>
          <h2 id="start" className="text-2xl font-semibold tracking-tight sm:text-3xl">Start Exploring a Research Paper.</h2>
          <p className="mt-3 max-w-xl leading-relaxed text-on-surface-variant">Analyse scholarly metadata, explore publication signals and understand what influences a paper’s screening assessment.</p>
        </div>
        <ButtonLink href="#scanner" className="shrink-0 px-6">Get Started<Arrow /></ButtonLink>
      </section>
    </>
  )
}
