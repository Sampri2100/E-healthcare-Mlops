"""
Synthetic Clinical Dataset Generator, Preprocessing Pipeline & Statistical Analysis (ANOVA + PCA).
Generates a deterministic >= 1,500-instance multimodal symptom + physiological dataset across 21 conditions
to support reproducible MLOps training, feature justification, and evaluation.
"""

import os
import json
from pathlib import Path
from typing import Dict, Any, Tuple, List

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler, LabelEncoder
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.feature_selection import f_classif
from sklearn.decomposition import PCA
from sklearn.model_selection import train_test_split

from .dataset import ALL_SYMPTOMS, DISEASES_DB

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = PROJECT_ROOT / "data"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"

CONTINUOUS_FEATURES = [
    "age_years",
    "body_temp_f",
    "heart_rate_bpm",
    "spo2_pct",
    "systolic_bp_mmhg",
    "crp_inflammation_mg_l",
]

SYMPTOM_COLUMNS = [f"sym_{s}" for s in ALL_SYMPTOMS]


def _physiological_profile(disease_name: str, severity: str, rng: np.random.Generator) -> Dict[str, float]:
    """Simulates realistic continuous clinical biomarkers conditioned on pathology."""
    d_low = disease_name.lower()

    is_febrile = any(k in d_low for k in ["pneumonia", "covid", "dengue", "typhoid", "pyelonephritis", "viral", "cholecystitis"])
    is_cardiopulm = any(k in d_low for k in ["coronary", "pneumonia", "covid", "thrombosis"])
    is_inflammatory = any(k in d_low for k in ["rheumatoid", "pneumonia", "pyelonephritis", "cholecystitis", "dengue", "covid"])
    is_stroke_cardiac = any(k in d_low for k in ["coronary", "stroke"])

    age = float(np.clip(rng.normal(58 if is_stroke_cardiac else 34, 13), 16, 88))
    temp = float(np.clip(rng.normal(101.6 if is_febrile else 98.5, 0.9 if is_febrile else 0.4), 96.8, 104.8))
    hr = float(np.clip(rng.normal(106 if (is_cardiopulm or is_febrile) else 76, 11), 52, 155))
    spo2 = float(np.clip(rng.normal(92.5 if is_cardiopulm else 98.2, 2.2 if is_cardiopulm else 0.9), 82.0, 100.0))
    sbp = float(np.clip(rng.normal(148 if is_stroke_cardiac else 121, 16), 88, 205))
    crp = float(np.clip(rng.normal(48.0 if is_inflammatory else 4.5, 15.0 if is_inflammatory else 2.5), 0.2, 180.0))

    return {
        "age_years": round(age, 1),
        "body_temp_f": round(temp, 2),
        "heart_rate_bpm": round(hr, 1),
        "spo2_pct": round(spo2, 1),
        "systolic_bp_mmhg": round(sbp, 1),
        "crp_inflammation_mg_l": round(crp, 2),
    }


def generate_synthetic_dataset(
    n_samples: int = 1500,
    random_seed: int = 42,
    save_csv: bool = True,
) -> pd.DataFrame:
    """
    Generates a deterministic synthetic clinical triage dataset (default 1,500 rows >= 1,000 MLOps rule).
    Injects ~3.5% missingness into continuous vitals/biomarkers to necessitate imputation preprocessing.
    """
    if n_samples < 1000:
        raise ValueError("MLOps guideline requires at least 1,000 synthetic instances.")

    rng = np.random.default_rng(random_seed)
    disease_names = list(DISEASES_DB.keys())
    num_diseases = len(disease_names)

    rows: List[Dict[str, Any]] = []
    for idx in range(n_samples):
        d_name = disease_names[idx % num_diseases]
        d_info = DISEASES_DB[d_name]
        core_syms = set(d_info["symptoms"])

        row: Dict[str, Any] = {"patient_case_id": f"SYN-{idx + 1:04d}"}

        # Simulate physiological & lab biomarkers
        phys = _physiological_profile(d_name, d_info.get("severity", "Moderate"), rng)
        for col, val in phys.items():
            # Inject 3.5% MCAR missing values to validate imputation pipeline
            row[col] = np.nan if rng.random() < 0.035 else val

        # Simulate binary symptom vector with clinical noise
        active_count = 0
        for s_id in ALL_SYMPTOMS:
            if s_id in core_syms:
                prob = 0.78
            else:
                prob = 0.025
            val = int(rng.random() < prob)
            row[f"sym_{s_id}"] = val
            active_count += val

        # Guarantee at least 2 core symptoms are active so no blank asymptomatic rows occur
        if active_count < 2 and len(core_syms) >= 2:
            chosen = rng.choice(sorted(list(core_syms)), size=2, replace=False)
            for c_sym in chosen:
                row[f"sym_{c_sym}"] = 1

        row["severity_tier"] = d_info.get("severity", "Moderate")
        row["disease_label"] = d_name
        rows.append(row)

    df = pd.DataFrame(rows)
    # Shuffle deterministically
    df = df.sample(frac=1.0, random_state=random_seed).reset_index(drop=True)

    if save_csv:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        csv_path = DATA_DIR / "synthetic_clinical_triage_1500.csv"
        df.to_csv(csv_path, index=False)

    return df


def build_preprocessor() -> ColumnTransformer:
    """
    Constructs a leak-free sklearn ColumnTransformer:
    - Continuous clinical biomarkers: median imputation + z-score StandardScaler
    - Binary symptom indicators: constant 0 imputation
    """
    continuous_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
    ])
    binary_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="constant", fill_value=0)),
    ])
    return ColumnTransformer(
        transformers=[
            ("continuous", continuous_pipe, CONTINUOUS_FEATURES),
            ("symptoms", binary_pipe, SYMPTOM_COLUMNS),
        ],
        remainder="drop",
    )


def run_statistical_feature_analysis(
    X_train_df: pd.DataFrame,
    y_train_encoded: np.ndarray,
    save_artifacts: bool = True,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Executes ANOVA F-test on continuous clinical features and PCA dimensionality analysis
    on the full standardized feature matrix to justify feature engineering decisions.
    """
    # 1. One-Way ANOVA F-test across continuous biomarkers
    imp = SimpleImputer(strategy="median")
    X_cont = imp.fit_transform(X_train_df[CONTINUOUS_FEATURES])
    f_scores, p_values = f_classif(X_cont, y_train_encoded)

    anova_records = []
    for feat, f_val, p_val in zip(CONTINUOUS_FEATURES, f_scores, p_values):
        anova_records.append({
            "feature": feat,
            "f_statistic": round(float(f_val), 4),
            "p_value": float(f"{p_val:.4e}"),
            "statistically_significant_p_lt_0_05": bool(p_val < 0.05),
        })
    anova_records.sort(key=lambda r: r["f_statistic"], reverse=True)

    anova_report = {
        "method": "One-Way ANOVA F-Test (sklearn.feature_selection.f_classif)",
        "num_classes": int(len(np.unique(y_train_encoded))),
        "num_train_samples": int(len(X_train_df)),
        "continuous_features_ranked": anova_records,
    }

    # 2. Principal Component Analysis (PCA) across full preprocessed feature space
    preprocessor = build_preprocessor()
    X_proc = preprocessor.fit_transform(X_train_df)

    pca_full = PCA(random_state=42)
    pca_full.fit(X_proc)
    cum_var = np.cumsum(pca_full.explained_variance_ratio_)

    n_80 = int(np.searchsorted(cum_var, 0.80) + 1)
    n_90 = int(np.searchsorted(cum_var, 0.90) + 1)
    n_95 = int(np.searchsorted(cum_var, 0.95) + 1)

    feature_names = CONTINUOUS_FEATURES + SYMPTOM_COLUMNS
    pc1_loadings_idx = np.argsort(np.abs(pca_full.components_[0]))[::-1][:8]
    top_pc1_drivers = [
        {"feature": feature_names[i], "loading_weight": round(float(pca_full.components_[0][i]), 4)}
        for i in pc1_loadings_idx
    ]

    pca_report = {
        "method": "Principal Component Analysis (sklearn.decomposition.PCA)",
        "total_input_features": int(X_proc.shape[1]),
        "components_for_80pct_variance": n_80,
        "components_for_90pct_variance": n_90,
        "components_for_95pct_variance": n_95,
        "top_10_explained_variance_ratio": [round(float(v), 5) for v in pca_full.explained_variance_ratio_[:10]],
        "top_pc1_feature_loadings": top_pc1_drivers,
    }

    if save_artifacts:
        ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
        with open(ARTIFACTS_DIR / "anova_feature_analysis.json", "w", encoding="utf-8") as f:
            json.dump(anova_report, f, indent=2)
        with open(ARTIFACTS_DIR / "pca_analysis.json", "w", encoding="utf-8") as f:
            json.dump(pca_report, f, indent=2)

    return anova_report, pca_report


def prepare_train_test_splits(
    df: pd.DataFrame,
    test_size: float = 0.20,
    random_seed: int = 42,
) -> Tuple[pd.DataFrame, pd.DataFrame, np.ndarray, np.ndarray, LabelEncoder]:
    """Performs stratified 80/20 train-test split preserving all 21 clinical disease proportions."""
    feature_cols = CONTINUOUS_FEATURES + SYMPTOM_COLUMNS
    X = df[feature_cols].copy()
    le = LabelEncoder()
    y = le.fit_transform(df["disease_label"].values)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=random_seed, stratify=y
    )
    return X_train, X_test, y_train, y_test, le
