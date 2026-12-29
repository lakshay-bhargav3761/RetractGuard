# Dataset

Built by `python -m src.dataset_builder`. Every record is real and comes from the sources below. Counts, exclusions, retrieval times and the checksum of the label file are written to [models/dataset_manifest.json](models/dataset_manifest.json).

| | Papers | Retracted | Journals | Published |
|---|---|---|---|---|
| Development | 1,380 | 345 | | 2012 to 2017 |
| Test | 620 | 155 | | 2018 |
| Study total | 2,000 | 500 | 850 | 2012 to 2018 |
| External sample | 480 | 120 | 433 | 2012 to 2018 |

No external paper is in the study. Of the 480, 99 come from a journal that also occurs in development, and 24 share an author with a development paper.

**Missing values.** Review time is missing for 49% of controls and 37% of retracted papers. Every other signal is at least 99% complete. The gap between the classes appears in every development year, so it is not random. A model given only the pattern of missing values reaches a ROC-AUC of 0.532, and removing review time changes the cross-validated PR-AUC from 0.473 to 0.470.

## Sources

| Source | Used for | Access |
|---|---|---|
| Retraction Watch (via Crossref) | Labels, reasons, dated journal and author retractions | CSV, `python -m src.download_labels` |
| OpenAlex | Papers, authors, citations, references, journals, sampling frame | REST API |
| Crossref | Journal samples, received and accepted dates | REST API |
| PubMed | Received and accepted dates that Crossref lacks | E-utilities |

The study tables and API cache are not in the repository. The builder recreates them.

## Target

Observation date: 730 days after publication. Horizon: the following 1,095 days.

| Outcome | Label |
|---|---|
| Retracted inside the horizon | 1 |
| Not retracted by the end of the horizon | 0 |
| Retracted after the horizon | 0, because it was not retracted in time |
| Retracted before the observation date | Excluded: already known |
| Horizon ends after 31 December 2023 | Excluded: outcome not fully observed |
| Marked retracted by OpenAlex but undated | Excluded |

The local Retraction Watch snapshot runs to April 2024, but monthly counts fall sharply after 2023, so labels are trusted only to the end of 2023. That limits publication years to 2012 to 2018.

Papers per year (retracted, controls): 2012: 49, 147. 2013: 38, 114. 2014: 49, 147. 2015: 67, 201. 2016: 63, 189. 2017: 79, 237. 2018: 155, 465. `src.verify` checks these against the study table.

## Inclusion criteria (same for both classes, and for scanned papers)

- Journal article or review with a DOI in OpenAlex
- A day-precise publication date
- At least one author and five references
- Not a correction, notice, editorial, letter or similar

## Sampling

1. **Retracted papers:** a random sample of Retraction Watch entries in the window, at most 12 per journal so that a few mass retractions do not dominate.
2. **Matched controls, three per paper:** up to two from the same journal and calendar year (same field preferred), the rest from the same field and year in any journal. The second kind keeps the journal's record informative, which journal matching alone would remove.
3. **External sample:** other retracted papers, with random journal articles from the same years and no matching.

A matched set shares one calendar year, so the split by year never divides a set. Seeds are fixed, and samples that Crossref draws at random are pinned in the cache. In the released build, Crossref did not answer for some journal samples. Those cases use same-field controls instead, and `journal_samples_unavailable` in the manifest counts them.

## Features

Fourteen features, each measured at or before the observation date. Definitions and the leakage audit are in `FEATURE_METADATA` in [src/config.py](src/config.py) and on the Methodology page of the app.

| Feature | Rule that prevents leakage |
|---|---|
| Citations (total, last 12 months, previous 12, change) | Dated citing papers up to the observation date, not today's total |
| Author output (maximum, mean) | Works from calendar years before publication |
| Prior author retractions | Notices dated before the observation date, excluding the paper itself |
| Co-author centrality and clustering | Works from the three years before publication |
| Self-citation ratio, author count | Fixed at publication |
| Journal retraction rate | Retractions before the observation date over works from earlier years |
| Review time | Received and accepted dates only; no other date is substituted |
| Open access | Gold, diamond and hybrid only. Bronze is excluded because publishers often open retracted papers afterwards |

Leakage that remains possible: OpenAlex corrects author profiles over time, and open-access status is known only as it is today.

## Changes from version 3

Version 3 had 257 papers. Its citation counts and open-access flags were present-day values, and its controls had no guaranteed follow-up. A separate legacy script also generated feature values from class-dependent random numbers; it has been removed. Version 3 results are kept in [models/history/v3_metrics.json](models/history/v3_metrics.json) and are not comparable.

## Reuse

Check the terms of each source before redistributing records. Retraction Watch data should be credited to Retraction Watch and Crossref.
