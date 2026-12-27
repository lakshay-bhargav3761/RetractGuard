import React from 'react'
import { Database, GitBranch, Scale, ShieldAlert, Cpu, CheckCircle2 } from 'lucide-react'

export default function MethodologyView() {
  const sections = [
    {
      icon: Database,
      title: '1. Real-World Data Sources & Matched Sampling',
      body: 'Positive-class records (retracted papers) are drawn exclusively from the genuine Retraction Watch database (filtered to confirmed Retraction notices with normalized DOIs and valid publication/retraction dates). Non-retracted control papers are retrieved live from OpenAlex and matched by publication year and primary research field, after excluding every DOI present anywhere in Retraction Watch. No synthetic publication records are included in training or evaluation.',
    },
    {
      icon: GitBranch,
      title: '2. Observation-Based Citation Activity & Feature Engineering',
      body: 'Instead of dividing total citations by paper age (which biases against older papers and distorts recent bursts), RetractGuard retrieves actual citing publication records from OpenAlex, deduplicates them, validates publication dates, and compares two equal-length 365-day windows: Latest 12 Months vs. Preceding 12 Months. This separates cumulative citation count from recent citation activity (increasing, stable, or decreasing) and explicitly distinguishes zero observed citations from unavailable citation history.',
    },
    {
      icon: CheckCircle2,
      title: '3. Strict Temporal Leakage Prevention & Missingness Handling',
      body: 'Author prior publications, verified prior author retractions (matched via OpenAlex Author IDs and Retraction Watch DOIs), historical co-authorship graphs, and journal retraction baselines are computed strictly prior to the target paper’s publication date. For training pairs, citation windows end strictly before retraction. Crossref peer-review turnaround is calculated only when both genuine received and accepted dates exist; missing features are explicitly flagged as Unavailable rather than replaced with fabricated defaults, and median imputation is fitted strictly inside training folds.',
    },
    {
      icon: Cpu,
      title: '4. Model Families, Imbalance Handling & Hyperparameter Tuning',
      body: 'We benchmark Logistic Regression (unregularized, L1 Lasso, L2 Ridge), Decision Trees (unpruned vs. cost-complexity pruned), Random Forest, XGBoost (tuned with RandomizedSearchCV optimizing Average Precision / PR-AUC), Soft VotingClassifier, and a StackingClassifier meta-learner. In-fold SMOTE oversampling is compared directly against class-weighted training inside Stratified Cross-Validation, alongside temporal year-based splits and journal-grouped cross-validation.',
    },
    {
      icon: Scale,
      title: '5. Probability Calibration, Operating Thresholds & Explainability',
      body: 'Model selection uses training-set cross-validation PR-AUC so the final 20% test partition remains untouched until evaluation. Predicted probabilities are calibrated with Platt scaling (Sigmoid CalibratedClassifierCV) on training folds and evaluated via Brier score and reliability curves. Individual predictions are explained with model-specific SHAP values (TreeExplainer for tree models), reporting feature values, availability status, and statistical direction.',
    },
    {
      icon: ShieldAlert,
      title: '6. Scientific Scope & Limitations',
      body: 'RetractGuard produces a statistical risk indicator, not proof of misconduct or future retraction. Because training uses a matched case-control ratio (not the ~0.04% global base rate of retractions), calibrated probabilities reflect risk relative to the matched cohort. Incomplete publisher metadata (such as missing Crossref editorial dates or unindexed PDFs without DOIs) increases uncertainty and must be considered alongside the data-completeness indicator.',
    },
  ]

  return (
    <div className="space-y-8">
      <div className="space-y-2">
        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-on-surface">
          Methodology &amp; Scientific Design
        </h1>
        <p className="text-sm sm:text-base text-on-surface-variant max-w-3xl leading-relaxed">
          An overview of how RetractGuard retrieves scholarly metadata, constructs leakage-free bibliometric and network features, calibrates retraction risk probabilities, and communicates uncertainty.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
        {sections.map((sec) => {
          const Icon = sec.icon
          return (
            <section
              key={sec.title}
              className="bg-surface-container-low border border-outline-variant/30 rounded-xl p-6 space-y-3"
            >
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-lg bg-primary-container/15 border border-primary-container/30 flex items-center justify-center shrink-0">
                  <Icon className="w-4 h-4 text-primary" />
                </div>
                <h2 className="text-base font-semibold text-on-surface">{sec.title}</h2>
              </div>
              <p className="text-sm text-on-surface-variant leading-relaxed">{sec.body}</p>
            </section>
          )
        })}
      </div>
    </div>
  )
}
