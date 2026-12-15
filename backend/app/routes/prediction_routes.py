import json
from pathlib import Path
from fastapi import APIRouter
from ..schemas import PredictRequest, PredictResponse
from ..ml.predictor import predict_health_condition, get_symptom_catalog
from ..ml.inference_logger import (
    log_tracked_inference,
    get_inference_telemetry_summary,
    get_active_model_version,
)

router = APIRouter(prefix="/api/predict", tags=["Health Prediction & MLOps Telemetry"])

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@router.get("/symptoms")
def get_available_symptoms():
    """Return all available symptoms to populate UI search and selection badges."""
    return {"symptoms": get_symptom_catalog()}


@router.post("/diagnose", response_model=PredictResponse)
def diagnose_condition(req: PredictRequest):
    """
    Processes patient symptoms, runs Bayesian data mining inference,
    logs structured MLOps latency/memory telemetry, and recommends required medical scans / lab tests.
    """
    prediction = log_tracked_inference(
        endpoint="/api/predict/diagnose",
        input_symptoms=req.symptoms,
        infer_fn=lambda: predict_health_condition(req.symptoms),
    )
    return prediction


@router.get("/telemetry")
def get_mlops_inference_telemetry(limit: int = 20):
    """
    Exposes aggregated MLOps inference observability metrics:
    active model version, total inferences, success rate (%), avg/p95 latency (ms),
    memory footprint (KB), and recent structured inference records.
    """
    return get_inference_telemetry_summary(limit_recent=min(max(limit, 1), 100))


@router.get("/model-info")
def get_registered_model_metadata():
    """Returns versioned champion model & dataset/ANOVA/PCA metadata from artifacts/model_metadata.json."""
    meta_path = PROJECT_ROOT / "artifacts" / "model_metadata.json"
    if meta_path.exists():
        with open(meta_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "model_name": "E-Healthcare Bayesian Clinical Triage Engine",
        "model_version": get_active_model_version(),
        "status": "active",
    }
