# RetractGuard

Explainable screening of scholarly papers. Enter a DOI or a PDF, and RetractGuard estimates how closely the paper's authorship, citation and journal record resembles that of papers that were later retracted.

> A statistical indicator, not proof of misconduct and not a prediction guarantee. See [LIMITATIONS.md](LIMITATIONS.md).

<!-- RESULTS:readme -->

## Run it

You need Python 3.12 and Node 22 or later. The label file is not in the repository; the first command below fetches it (about 60 MB).

```bash
python -m venv .venv
.venv\Scripts\activate            # macOS and Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m src.download_labels     # skip if data/retractions.csv exists
```

Then start two terminals:

```bash
python -m backend.app             # terminal 1: API on port 5000
```

```bash
cd frontend                       # terminal 2: site on port 5173
npm install
npm run dev
```

Open http://localhost:5173. For containers and production, see [DEPLOYMENT.md](DEPLOYMENT.md).

## Test it

```bash
python -m pytest
cd frontend && npm test && npm run test:e2e
```

Details: [TESTING.md](TESTING.md).

## Rebuild the model

```bash
python -m src.dataset_builder --wait-for-budget
python -m src.train
```

Without an OpenAlex key, a first build can need more than one day of the free query budget. It resumes from its cache.

## Documentation

[Architecture](ARCHITECTURE.md) | [Dataset](DATASET.md) | [Methodology](METHODOLOGY.md) | [API](API.md) | [Deployment](DEPLOYMENT.md) | [Testing](TESTING.md) | [Limitations](LIMITATIONS.md)
