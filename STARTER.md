# Triage MLOps starter

This is an AI-assisted learning scaffold. It contains a synthetic example and a validation exercise. This note describes the initial scaffold before the attributed import. Never use it for patient decisions or enter patient information.

## Run from the repository root with Python 3.12

    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    .venv\Scripts\python -m unittest discover -s tests -v

The scaffold tests use only the standard library. The root requirements now cover the imported application.

## Development plan

1. Agree on a synthetic data schema and evaluation target. Document the generator assumptions and random seed. The example fixture is for validation only.
2. Data and modelling contributor: implement generation, split before preprocessing, compare a baseline with a second estimator and record validation metrics in MLflow. Preserve a separate final test set.
3. Infrastructure contributor: extend CI with a training smoke test, package a prediction interface in Docker, then test version reporting and latency logging with synthetic inputs.
4. Together: review each other's pull requests, reproduce the run from a clean checkout and record limitations, actual contributions and sources in the report.

The manual release workflow checks tests only. Add deployment once a target is selected and access is approved. Use personal GitHub accounts for your own work. Credit any reused code and follow the course rules on AI assistance.
