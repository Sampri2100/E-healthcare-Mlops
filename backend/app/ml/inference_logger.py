"""
Structured ML Inference Telemetry Logger for E-Healthcare.
Captures batch/single-request inputs, predicted class, confidence, model version,
execution latency (ms), memory delta (KB), and success status into JSON Lines
(logs/inference_metrics.jsonl) and formatted console logs for MLOps observability.
"""

import json
import logging
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[3]
LOGS_DIR = PROJECT_ROOT / "logs"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
INFERENCE_LOG_FILE = LOGS_DIR / "inference_metrics.jsonl"

logger = logging.getLogger("MLOpsInference")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("[%(asctime)s] [%(name)s] [%(levelname)s] %(message)s")
    )
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def get_active_model_version() -> str:
    """Reads registered model version from artifacts/model_metadata.json if present."""
    meta_path = ARTIFACTS_DIR / "model_metadata.json"
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return str(data.get("model_version", "bayesian-clinical-triage-v3.0.0"))
        except Exception:
            pass
    return "bayesian-clinical-triage-v3.0.0"


def log_tracked_inference(
    endpoint: str,
    input_symptoms: List[str],
    infer_fn: Callable[[], Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Executes `infer_fn()`, measures wall-clock latency (ms) and peak heap allocation (KB),
    writes a structured telemetry record to logs/inference_metrics.jsonl, and returns
    the exact unmodified prediction payload.
    """
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    model_version = get_active_model_version()

    was_tracing = tracemalloc.is_tracing()
    if not was_tracing:
        tracemalloc.start()

    start_mem, _ = tracemalloc.get_traced_memory()
    t0 = time.perf_counter()
    success = True
    error_msg: Optional[str] = None
    result: Dict[str, Any] = {}

    try:
        result = infer_fn()
        if result.get("error"):
            success = False
            error_msg = str(result.get("error"))
        return result
    except Exception as exc:
        success = False
        error_msg = str(exc)
        raise
    finally:
        latency_ms = round((time.perf_counter() - t0) * 1000, 3)
        _, peak_mem = tracemalloc.get_traced_memory()
        if not was_tracing:
            tracemalloc.stop()
        peak_delta_kb = round(max(peak_mem - start_mem, 0) / 1024.0, 2)

        top_disease = result.get("top_disease")
        if not top_disease and isinstance(result.get("top_candidate"), dict):
            top_disease = result["top_candidate"].get("disease")

        confidence = result.get("confidence_percentage")
        if confidence is None and isinstance(result.get("top_candidate"), dict):
            prob = result["top_candidate"].get("probability", 0.0)
            confidence = round(float(prob) * 100, 1) if prob <= 1.0 else round(float(prob), 1)

        record = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "endpoint": endpoint,
            "model_version": model_version,
            "input_symptom_count": len(input_symptoms or []),
            "input_symptoms": list(input_symptoms or [])[:10],
            "top_prediction": top_disease,
            "confidence_pct": confidence,
            "latency_ms": latency_ms,
            "memory_delta_kb": peak_delta_kb,
            "estimated_compute_cost_usd": round(latency_ms * 0.0000002, 9),
            "success": success,
            "error": error_msg,
        }

        try:
            with open(INFERENCE_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
        except Exception as log_err:
            logger.warning(f"Could not append to inference_metrics.jsonl: {log_err}")

        logger.info(
            f"endpoint={endpoint} | version={model_version} | inputs={len(input_symptoms or [])} | "
            f"pred='{top_disease}' ({confidence}%) | latency={latency_ms}ms | "
            f"mem={peak_delta_kb}KB | success={success}"
        )


def get_inference_telemetry_summary(limit_recent: int = 20) -> Dict[str, Any]:
    """Aggregates structured inference logs for live operational monitoring."""
    if not INFERENCE_LOG_FILE.exists():
        return {
            "model_version": get_active_model_version(),
            "total_inferences": 0,
            "success_rate_pct": 100.0,
            "avg_latency_ms": 0.0,
            "p95_latency_ms": 0.0,
            "avg_memory_delta_kb": 0.0,
            "recent_runs": [],
        }

    records: List[Dict[str, Any]] = []
    with open(INFERENCE_LOG_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except Exception:
                    continue

    if not records:
        return {
            "model_version": get_active_model_version(),
            "total_inferences": 0,
            "success_rate_pct": 100.0,
            "avg_latency_ms": 0.0,
            "p95_latency_ms": 0.0,
            "avg_memory_delta_kb": 0.0,
            "recent_runs": [],
        }

    latencies = sorted(float(r.get("latency_ms", 0.0)) for r in records)
    mem_vals = [float(r.get("memory_delta_kb", 0.0)) for r in records]
    successes = sum(1 for r in records if r.get("success"))
    p95_idx = min(int(len(latencies) * 0.95), len(latencies) - 1)

    return {
        "model_version": get_active_model_version(),
        "total_inferences": len(records),
        "success_rate_pct": round((successes / len(records)) * 100.0, 2),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 3),
        "p95_latency_ms": round(latencies[p95_idx], 3),
        "avg_memory_delta_kb": round(sum(mem_vals) / len(mem_vals), 2),
        "recent_runs": records[-limit_recent:],
    }
