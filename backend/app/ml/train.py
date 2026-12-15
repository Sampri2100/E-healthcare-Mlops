"""
MLOps Training, Experiment Tracking (MLflow) & Evaluation Pipeline for E-Healthcare.
Preserves the existing Bayesian Disease Prediction Engine evaluation while executing:
1. 1,500-instance synthetic clinical dataset generation (data/synthetic_clinical_triage_1500.csv)
2. Leak-free preprocessing (Median Imputation + StandardScaler) & statistical feature analysis (ANOVA + PCA)
3. Multi-algorithm hyperparameter experiments logged to MLflow & registered model artifacts (artifacts/)
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any

import joblib
import numpy as np
import os
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
import mlflow
from sklearn.pipeline import Pipeline
from sklearn.naive_bayes import GaussianNB
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    log_loss,
)

from .predictor import predict_health_condition, get_symptom_catalog
from .dataset import DISEASES_DB
from .synthetic_pipeline import (
    PROJECT_ROOT,
    DATA_DIR,
    ARTIFACTS_DIR,
    CONTINUOUS_FEATURES,
    SYMPTOM_COLUMNS,
    generate_synthetic_dataset,
    build_preprocessor,
    run_statistical_feature_analysis,
    prepare_train_test_splits,
)


def run_mlops_training_pipeline(n_samples: int = 1500, random_seed: int = 42) -> Dict[str, Any]:
    """
    Runs end-to-end synthetic dataset generation, ANOVA/PCA justification,
    multi-model hyperparameter search tracked via MLflow, and champion model serialization.
    """
    print(f"[MLOps] Step 1/4: Generating synthetic clinical dataset ({n_samples} instances)...")
    df = generate_synthetic_dataset(n_samples=n_samples, random_seed=random_seed, save_csv=True)
    X_train, X_test, y_train, y_test, label_encoder = prepare_train_test_splits(
        df, test_size=0.20, random_seed=random_seed
    )

    print("[MLOps] Step 2/4: Running preprocessing, One-Way ANOVA F-test & PCA variance analysis...")
    anova_report, pca_report = run_statistical_feature_analysis(
        X_train, y_train, save_artifacts=True
    )

    # Configure local SQLite-backed MLflow tracking store (MLflow 3.x default for `mlflow ui`)
    mlflow_db_uri = f"sqlite:///{(PROJECT_ROOT / 'mlflow.db').as_posix()}"
    mlflow.set_tracking_uri(mlflow_db_uri)
    experiment_name = "E_Healthcare_Clinical_Triage_MLOps"
    mlflow.set_experiment(experiment_name)

    candidates = [
        (
            "GaussianNB_var_smoothing_1e-2",
            GaussianNB(var_smoothing=1e-2),
            {"algorithm": "GaussianNB", "var_smoothing": 1e-2},
        ),
        (
            "LogisticRegression_C_0.5",
            LogisticRegression(C=0.5, max_iter=1000, random_state=random_seed),
            {"algorithm": "LogisticRegression", "C": 0.5, "max_iter": 1000},
        ),
        (
            "LogisticRegression_C_2.0",
            LogisticRegression(C=2.0, max_iter=1000, random_state=random_seed),
            {"algorithm": "LogisticRegression", "C": 2.0, "max_iter": 1000},
        ),
        (
            "RandomForest_n150_depth18",
            RandomForestClassifier(
                n_estimators=150, max_depth=18, random_state=random_seed, n_jobs=1
            ),
            {"algorithm": "RandomForestClassifier", "n_estimators": 150, "max_depth": 18},
        ),
    ]

    print(f"[MLOps] Step 3/4: Tracking {len(candidates)} candidate experiments in MLflow...")
    best_run: Dict[str, Any] = {}
    best_pipeline = None
    all_runs_summary = []

    for run_name, estimator, hyperparams in candidates:
        pipe = Pipeline([
            ("preprocessor", build_preprocessor()),
            ("classifier", estimator),
        ])

        with mlflow.start_run(run_name=run_name) as active_run:
            t0 = time.perf_counter()
            pipe.fit(X_train, y_train)
            train_time_ms = round((time.perf_counter() - t0) * 1000, 2)

            t_inf = time.perf_counter()
            y_pred = pipe.predict(X_test)
            y_proba = pipe.predict_proba(X_test)
            batch_inf_ms = round((time.perf_counter() - t_inf) * 1000, 2)

            acc = round(float(accuracy_score(y_test, y_pred)), 4)
            macro_f1 = round(float(f1_score(y_test, y_pred, average="macro")), 4)
            prec = round(float(precision_score(y_test, y_pred, average="weighted", zero_division=0)), 4)
            rec = round(float(recall_score(y_test, y_pred, average="weighted", zero_division=0)), 4)
            ll = round(float(log_loss(y_test, y_proba)), 4)

            mlflow.log_params({
                **hyperparams,
                "dataset_rows": len(df),
                "train_rows": len(X_train),
                "test_rows": len(X_test),
                "num_features": X_train.shape[1],
                "num_classes": len(label_encoder.classes_),
                "pca_95pct_components": pca_report["components_for_95pct_variance"],
            })
            mlflow.log_metrics({
                "test_accuracy": acc,
                "macro_f1": macro_f1,
                "weighted_precision": prec,
                "weighted_recall": rec,
                "test_log_loss": ll,
                "train_duration_ms": train_time_ms,
                "batch_inference_latency_ms": batch_inf_ms,
            })
            mlflow.log_artifact(str(ARTIFACTS_DIR / "anova_feature_analysis.json"))
            mlflow.log_artifact(str(ARTIFACTS_DIR / "pca_analysis.json"))

            run_record = {
                "run_name": run_name,
                "mlflow_run_id": active_run.info.run_id,
                "hyperparameters": hyperparams,
                "metrics": {
                    "test_accuracy": acc,
                    "macro_f1": macro_f1,
                    "weighted_precision": prec,
                    "weighted_recall": rec,
                    "test_log_loss": ll,
                    "batch_inference_latency_ms": batch_inf_ms,
                },
            }
            all_runs_summary.append(run_record)
            print(
                f"   -> {run_name}: Accuracy={acc:.4f}, Macro-F1={macro_f1:.4f}, "
                f"LogLoss={ll:.4f}, Latency={batch_inf_ms}ms"
            )

            if not best_run or macro_f1 > best_run["metrics"]["macro_f1"]:
                best_run = run_record
                best_pipeline = pipe

    print(f"[MLOps] Step 4/4: Registering champion artifact ({best_run['run_name']})...")
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    artifact_bundle = {
        "pipeline": best_pipeline,
        "label_encoder": label_encoder,
        "continuous_features": CONTINUOUS_FEATURES,
        "symptom_columns": SYMPTOM_COLUMNS,
        "model_version": "e-healthcare-triage-v3.1.0",
    }
    model_path = ARTIFACTS_DIR / "triage_model_v3.joblib"
    joblib.dump(artifact_bundle, model_path)

    metadata = {
        "model_name": "E-Healthcare Multimodal Clinical Triage Classifier",
        "model_version": "e-healthcare-triage-v3.1.0",
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "mlflow_experiment": experiment_name,
        "champion_run": best_run,
        "all_experiment_runs": all_runs_summary,
        "dataset_summary": {
            "csv_path": "data/synthetic_clinical_triage_1500.csv",
            "total_instances": len(df),
            "train_instances": len(X_train),
            "test_instances": len(X_test),
            "total_features": X_train.shape[1],
            "num_classes": len(label_encoder.classes_),
        },
        "top_anova_biomarker": anova_report["continuous_features_ranked"][0],
        "pca_summary": {
            "components_80pct": pca_report["components_for_80pct_variance"],
            "components_90pct": pca_report["components_for_90pct_variance"],
            "components_95pct": pca_report["components_for_95pct_variance"],
        },
    }
    with open(ARTIFACTS_DIR / "model_metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    return metadata


def run_evaluation():
    """Original clinical sanity evaluation across benchmark symptom combinations (preserved)."""
    print("\nTesting Disease Prediction Engine across sample cases...\n")
    test_cases = [
        ("Pneumonia", ["high_fever", "productive_cough_phlegm", "breathlessness_shortness_of_breath", "chest_tightness"]),
        ("COVID-19", ["high_fever", "dry_cough", "loss_of_taste_smell", "fatigue"]),
        ("Typhoid Fever", ["high_fever", "abdominal_pain", "severe_headache", "loss_of_appetite"]),
        ("Cardiac Warning", ["sharp_chest_pain", "palpitations_rapid_heartbeat", "sweating", "dizziness_lightheadedness"]),
        ("Gastroenteritis", ["vomiting", "diarrhea", "abdominal_pain", "nausea"]),
    ]

    for expected, symptoms in test_cases:
        result = predict_health_condition(symptoms)
        print(f"Symptoms: {symptoms}")
        print(f"-> Predicted: {result['top_disease']} ({result['confidence_percentage']}%)")
        print(f"-> Recommended Specialist: {result['specialist_recommended']}")
        print(f"-> Recommended Tests: {result['recommended_diagnostic_tests']}")
        print(f"-> Needs Lab Report Upload: {result['needs_lab_reports']}")
        print("-" * 60)


if __name__ == "__main__":
    run_mlops_training_pipeline()
    run_evaluation()
