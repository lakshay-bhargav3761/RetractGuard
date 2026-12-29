# Limitations and responsible use

RetractGuard is a research and portfolio project. It estimates how closely a paper's metadata resembles that of papers that were later retracted.

## In numbers

- In the test set, 64% of flagged papers were not retracted, and 15% of retracted papers were missed.
- The three categories overlap in outcome: 9% of Low, 30% of Moderate and 48% of High test papers were retracted. In the external sample, 76% of High papers were (39 of 51).
- Results differ by period and field. External ROC-AUC is 0.69 for 2012 to 2014 and 0.88 for 2015 to 2016, and for biochemistry its interval (0.46 to 0.82) includes guessing. Most fields have too few papers to judge.
- The choice between the random forest and logistic regression was close. The latter missed the selection rule by 0.0004, and the test difference in PR-AUC is 0.040 (0.000 to 0.083).
- Calibration error grows from 0.019 in development to 0.066 on the 2018 papers.
- Author signals carry most of the information. Removing them lowers cross-validated PR-AUC by 0.110, and removing either of the other groups by less than 0.01.

## What a score is not

- **Not evidence of misconduct.** Papers are retracted for honest error, publisher mistakes, legal reasons and misconduct alike.
- **Not a real-world probability.** The study over-samples retractions heavily. In the wider literature the same score corresponds to a far smaller chance.
- **Not a certificate.** Most problems in the literature are never investigated. A low score says nothing about whether a paper is right.
- **Not a reading of the paper.** Text, images, data and statistics are not examined.

## Data

- **Retraction is a filtered outcome.** It reflects scrutiny, journal policy and reporting, so the model partly learns who gets investigated.
- **Structural bias.** Patterns can stand for a country, field, language or publisher. No fairness analysis by author characteristics was done, because reliable attributes are not available.
- **Period.** Training papers were published from 2012 to 2017, and test papers in 2018. Practices such as paper mills have changed since. Papers from other years get an exploratory score without a category.
- **No tested forecasts.** For every paper from 2012 to 2018, the prediction window has closed. Full results are retrospective, and forecasts for newer papers have not been tested.
- **Heavily cited papers.** Live analysis reads at most 2,000 citing works. Above that, the citation signals are unavailable. No study paper had more than 1,495 citations.
- **Coverage.** Sources are weaker for non-English and non-DOI literature, and author profiles can be split or merged.
- **Early retractions are out of scope.** Papers retracted in their first 24 months are excluded, because the prediction is made at month 24.
- **Undetected cases.** Some controls may deserve retraction and are labelled as not retracted.

## Method

- Matching by journal, field and year makes the task harder than separating random papers, and makes the study unlike the real literature.
- Labels used for tuning run past the date at which the test papers were observed. The "matured labels" check in Model Analytics removes that advantage.
- The external sample comes from the same sources, so it does not test other databases.
- Missing values are replaced by the training median, so a paper with few signals drifts towards an average score. Such papers get no category, or no score.
- SHAP describes the model, not causes, and splits credit among correlated signals.

## Do not use it to

- accuse or publicly name an author, group or institution
- decide on hiring, promotion, funding, admission or publication
- rank people, institutions or countries

A reasonable use is choosing which papers a trained person should look at first, with the signals and limitations in view.
