"""Exercise only the local synthetic demonstration service."""
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def call(path, data=None):
    req = Request("http://127.0.0.1:8000/api/" + path,
                  None if data is None else json.dumps(data).encode(),
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as response:
        return json.load(response)


def main():
    for attempt in range(60):
        try:
            if call("health")["status"] == "healthy":
                break
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(2)
    else:
        raise RuntimeError("Health check timed out")
    before = call("predict/telemetry")["total_inferences"]
    try:
        call("predict/diagnose", {"symptoms": ["invalid_demo_input"]})
    except HTTPError as exc:
        if exc.code != 422:
            raise
    else:
        raise RuntimeError("Unknown symptom accepted")
    prediction = call("predict/diagnose", {"symptoms": ["high_fever", "dry_cough", "fatigue"]})
    assert prediction.get("top_disease")
    telemetry = call("predict/telemetry?limit=1")
    assert telemetry["total_inferences"] > before
    row = telemetry["recent_runs"][0]
    assert row["success"] and row["latency_ms"] >= 0
    assert row["model_version"].startswith("bayesian-")
    assert not {"input_symptoms", "top_prediction", "confidence_pct"}.intersection(row)
    result = {"health": "healthy", "invalid_input": 422, "prediction_returned": True, "telemetry": row}
    Path("smoke_result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
