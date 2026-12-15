"""Regression checks for the AI-assisted SEE integration."""
import hashlib
import json
import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app.ml.synthetic_pipeline import ARTIFACTS_DIR as store, DATA_DIR

client = TestClient(app)


def read(name):
    return json.loads((store / name).read_text(encoding="utf-8"))


def test_split_and_train_only_medians():
    from sklearn.model_selection import train_test_split
    m = read("model_metadata.json")
    csv = DATA_DIR / "synthetic_clinical_triage_1500.csv"
    assert hashlib.sha256(csv.read_bytes()).hexdigest() == m["dataset_sha256"]
    df = pd.read_csv(csv).set_index("patient_case_id", verify_integrity=True)
    parts = read("split_manifest.json")
    assert sorted(sum(parts.values(), [])) == sorted(df.index)
    dev, test = train_test_split(df, test_size=0.2, stratify=df.disease_label, random_state=m["seed"])
    train, val = train_test_split(dev, test_size=0.25, stratify=dev.disease_label, random_state=m["seed"])
    for name, frame in zip(["train", "validation", "test"], [train, val, test]):
        assert parts[name] == frame.index.tolist()
        assert frame.disease_label.nunique() == 21
    path = store / "triage_model_v3.joblib"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == m["model_sha256"]
    bundle = joblib.load(path)
    prep = bundle["pipeline"].named_steps["preprocessor"]
    assert "patient_case_id" not in prep.feature_names_in_
    imputer = prep.named_transformers_["continuous"].named_steps["imputer"]
    np.testing.assert_allclose(imputer.statistics_, train[bundle["continuous_features"]].median())


def test_locked_evaluation():
    m = read("model_metadata.json")
    report = read("heldout_evaluation.json")
    assert m["reload_verified"] and report["macro_f1"] >= 0.85
    assert m["heldout"]["macro_f1"] == report["macro_f1"]
    cm = np.asarray(report["confusion_matrix"])
    assert cm.shape == (21, 21) and cm.sum() == m["dataset_summary"]["test_instances"]
    assert cm.trace() == report["correct"]
    assert all("recall" in report["per_class"][k] for k in report["labels"])
    assert max(m["all_experiment_runs"], key=lambda x: x["metrics"]["macro_f1"]) == m["champion_run"]


@pytest.mark.parametrize("body", [{}, {"symptoms": []}, {"symptoms": "fatigue"},
                                  {"symptoms": ["unknown"]}, {"symptoms": ["fatigue", "typo"]}])
def test_invalid(body):
    assert client.post("/api/predict/diagnose", json=body).status_code == 422


def test_duplicates_and_private_telemetry():
    url = "/api/predict/diagnose"
    single = client.post(url, json={"symptoms": ["fatigue"]})
    double = client.post(url, json={"symptoms": ["fatigue", "fatigue"]})
    assert single.status_code == double.status_code == 200
    assert single.json() == double.json()
    row = client.get("/api/predict/telemetry?limit=1").json()["recent_runs"][0]
    assert row["model_version"].startswith("bayesian-")
    assert row["input_symptom_count"] == 1
    assert not {"input_symptoms", "top_prediction", "confidence_pct"}.intersection(row)
