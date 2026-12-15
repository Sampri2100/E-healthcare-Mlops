# Synthetic demo and reproducible evaluation

Yogeshwaran created the original application. Codex implemented the evaluation, API validation and CI preview updates. These changes are not individual student contributions.

Use only disposable synthetic records. Run commands from the root of a clean checkout. Do not use real messaging keys, patient data or a public network.

## Launch in Docker

    docker build -t triage:demo .
    docker run --rm --name see-preview -e ENABLE_CELLULAR_SMS=false -p 127.0.0.1:8000:8000 triage:demo

Open http://127.0.0.1:8000 and run the following in a second terminal with Python 3.12.

    python smoke_demo.py

The script checks health, rejection of unknown symptom IDs, a synthetic prediction and log redaction. POST /api/predict/diagnose accepts {"symptoms":["high_fever","dry_cough","fatigue"]}. Expect HTTP 200 and a top_disease field. Empty lists, invalid IDs and malformed input return 422. See GET /api/predict/symptoms for IDs.

## Local training and tests

In an isolated Python 3.12 environment, set ENABLE_CELLULAR_SMS=false and run:

    python -m pip install -r requirements.txt
    python -m backend.app.ml.train
    python seed_data.py
    python -m pytest tests/ -v
    python -m mlflow ui --backend-store-uri sqlite:///mlflow.db --host 127.0.0.1 --port 5000

For a native demo use python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 in a separate terminal.
Training uses seed 2026 and 900/300/300 train, validation and holdout rows. The first highest validation macro F1 wins. Only that classifier receives the final 300 cases. Review artifacts/heldout_evaluation.json for recall and confusion counts, and artifacts/split_manifest.json for case IDs. The interactive API uses a separate Bayesian scorer. Neither output establishes clinical validity.

## Release and rollback

GitHub Actions tests the pipeline, deploys a temporary local Docker preview on the runner, checks it, uploads evaluation evidence and removes the preview. No public deployment is enabled. For rollback, stop the preview, check out the previous green commit in a clean folder and rebuild with a new tag. Run the smoke test before reuse. IMPORT-SHA256.txt documents the initial import only.
