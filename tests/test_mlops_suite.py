"""
Automated MLOps Unit & FastAPI Integration Test Suite (`pytest`).
Validates:
1. Synthetic dataset integrity (>= 1,000 rows, 21 clinical classes, feature schema)
2. Statistical feature engineering & preprocessing artifacts (One-Way ANOVA + PCA)
3. Registered MLflow model artifact & Bayesian prediction engine consistency
4. Structured ML inference telemetry logging (latency, memory, model version, success rate)
5. External API retry-with-exponential-backoff resilience on transient HTTP 503 failures
6. Secret management hygiene (zero hardcoded live API keys in tracked source files)
7. FastAPI live endpoints (/api/health, /api/predict/*, Auth + Closed-Loop triage APIs)
"""

import json
import subprocess
from pathlib import Path
from unittest.mock import patch, MagicMock

import joblib
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.ml.predictor import predict_health_condition, get_symptom_catalog
from backend.app.ml.synthetic_pipeline import (
    PROJECT_ROOT,
    CONTINUOUS_FEATURES,
    SYMPTOM_COLUMNS,
    build_preprocessor,
)
from backend.sms_service import send_cellular_sms

client = TestClient(app)


# ---------------------------------------------------------------------------
# 1. Dataset, Preprocessing, ANOVA/PCA & Registered Model Artifact Unit Tests
# ---------------------------------------------------------------------------

def test_synthetic_dataset_meets_mlops_minimum():
    csv_path = PROJECT_ROOT / "data" / "synthetic_clinical_triage_1500.csv"
    assert csv_path.exists(), "Synthetic dataset CSV missing; run `python -m backend.app.ml.train`."
    df = pd.read_csv(csv_path)
    assert len(df) >= 1000, f"Expected >= 1,000 rows per MLOps rubric, got {len(df)}"
    assert df["disease_label"].nunique() == 21
    for col in CONTINUOUS_FEATURES:
        assert col in df.columns


def test_anova_and_pca_statistical_artifacts():
    anova_path = PROJECT_ROOT / "artifacts" / "anova_feature_analysis.json"
    pca_path = PROJECT_ROOT / "artifacts" / "pca_analysis.json"
    assert anova_path.exists() and pca_path.exists()

    with open(anova_path, "r", encoding="utf-8") as f:
        anova = json.load(f)
    with open(pca_path, "r", encoding="utf-8") as f:
        pca = json.load(f)

    assert len(anova["continuous_features_ranked"]) == len(CONTINUOUS_FEATURES)
    assert anova["continuous_features_ranked"][0]["f_statistic"] > 10.0
    assert 1 <= pca["components_for_80pct_variance"] <= pca["components_for_95pct_variance"]


def test_registered_champion_model_artifact_inference():
    model_path = PROJECT_ROOT / "artifacts" / "triage_model_v3.joblib"
    meta_path = PROJECT_ROOT / "artifacts" / "model_metadata.json"
    assert model_path.exists() and meta_path.exists()

    bundle = joblib.load(model_path)
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    assert meta["champion_run"]["metrics"]["macro_f1"] >= 0.85
    csv_path = PROJECT_ROOT / "data" / "synthetic_clinical_triage_1500.csv"
    sample_df = pd.read_csv(csv_path).head(8)
    X_sample = sample_df[CONTINUOUS_FEATURES + SYMPTOM_COLUMNS]
    preds = bundle["pipeline"].predict(X_sample)
    probas = bundle["pipeline"].predict_proba(X_sample)
    assert len(preds) == 8
    assert probas.shape == (8, 21)


def test_bayesian_clinical_predictor_consistency():
    catalog = get_symptom_catalog()
    assert len(catalog) >= 75

    cardiac = predict_health_condition([
        "sharp_chest_pain",
        "pain_radiating_to_arm_jaw",
        "cold_clammy_sweats",
        "breathlessness_shortness_of_breath",
    ])
    assert "Coronary" in cardiac["top_disease"]
    assert cardiac["confidence_percentage"] >= 80.0
    assert cardiac["needs_lab_reports"] is True

    empty = predict_health_condition([])
    assert empty["top_disease"] is None
    assert "error" in empty


# ---------------------------------------------------------------------------
# 2. API Resilience (Retry with Exponential Backoff) & Secret Hygiene Tests
# ---------------------------------------------------------------------------

def test_sms_gateway_exponential_backoff_retry_recovers_from_503(monkeypatch):
    monkeypatch.setenv("FAST2SMS_API_KEY", "unit_test_dummy_token")

    resp_503 = MagicMock()
    resp_503.status_code = 503
    resp_503.content = b'{"return": false, "message": "Service Temporarily Unavailable"}'
    resp_503.json.return_value = {"return": False, "message": "Service Temporarily Unavailable"}

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.content = b'{"return": true, "request_id": "REQ-RETRY-OK"}'
    resp_200.json.return_value = {"return": True, "request_id": "REQ-RETRY-OK"}

    with patch("backend.sms_service.time.sleep") as mock_sleep, \
         patch("backend.sms_service.requests.post", side_effect=[resp_503, resp_200]) as mock_post:
        res = send_cellular_sms("2025550134", "MLOps Retry Verification", force=True)

    assert res["success"] is True
    assert res["sid"] == "REQ-RETRY-OK"
    assert res["attempts"] == 2
    assert "latency_ms" in res
    assert mock_post.call_count == 2
    mock_sleep.assert_called_once_with(1.0)


def test_zero_hardcoded_live_api_keys_in_python_source():
    """Ensures no hardcoded live gateway credentials remain in tracked .py files."""
    for py_file in (PROJECT_ROOT / "backend").rglob("*.py"):
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        assert "FALLBACK_FAST2SMS_API_KEY" not in content, f"Fallback secret found in {py_file}"
        assert "0143Vm2Do" not in content, f"Hardcoded API key leaked in {py_file}"


# ---------------------------------------------------------------------------
# 3. FastAPI End-to-End Integration & Telemetry Tests
# ---------------------------------------------------------------------------

def test_health_and_model_registry_endpoints():
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

    info = client.get("/api/predict/model-info")
    assert info.status_code == 200
    body = info.json()
    assert "model_version" in body
    assert body["dataset_summary"]["total_instances"] >= 1000


def test_diagnose_endpoint_and_structured_inference_telemetry():
    before = client.get("/api/predict/telemetry").json()["total_inferences"]

    payload = {
        "symptoms": [
            "high_fever",
            "dry_cough",
            "loss_of_taste_smell",
            "fatigue",
        ]
    }
    res = client.post("/api/predict/diagnose", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["top_disease"] is not None
    assert data["confidence_percentage"] > 50.0
    assert isinstance(data["recommended_diagnostic_tests"], list)

    telemetry = client.get("/api/predict/telemetry").json()
    assert telemetry["total_inferences"] >= before + 1
    assert telemetry["success_rate_pct"] > 0.0
    latest = telemetry["recent_runs"][-1]
    assert latest["endpoint"] == "/api/predict/diagnose"
    assert latest["latency_ms"] >= 0.0
    assert "memory_delta_kb" in latest


def test_authenticated_closed_loop_clinical_endpoints():
    test_email = "mlops_pytest_verifier@neurocare.org"
    test_password = "SecureTestPassword123!"

    reg = client.post("/api/auth/register", json={
        "full_name": "MLOps Automated Verifier",
        "email": test_email,
        "password": test_password,
        "role": "patient",
        "phone": "+12025550155",
        "age": 34,
        "gender": "Male",
        "blood_group": "O+",
    })
    if reg.status_code == 200:
        token = reg.json()["access_token"]
    else:
        login = client.post("/api/auth/login", json={
            "email": test_email,
            "password": test_password,
        })
        assert login.status_code == 200, f"Auth failed: {login.text}"
        token = login.json()["access_token"]

    headers = {"Authorization": f"Bearer {token}"}

    cat_res = client.get("/api/closed-loop/symptoms-catalog")
    assert cat_res.status_code == 200
    assert cat_res.json()["total_symptoms_count"] >= 75

    unc_res = client.post(
        "/api/closed-loop/uncertainty-assess",
        json={"symptoms": ["sharp_chest_pain", "breathlessness_shortness_of_breath"]},
        headers=headers,
    )
    assert unc_res.status_code == 200
    u_data = unc_res.json()
    assert "shannon_entropy" in u_data
    assert 0.0 <= u_data["uncertainty_score"] <= 100.0
