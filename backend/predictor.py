"""Loads the trained FurCast model and prepares new pets for prediction."""
from pathlib import Path

import joblib
import pandas as pd

MODEL_PATH = Path(__file__).parent / "model" / "model.joblib"

# Placeholder names that count as "no name" (same list as in the notebook)
NO_NAME = ["", "no name", "no name yet", "noname", "unknown", "none", "nameless"]


def load_bundle(path: Path = MODEL_PATH) -> dict:
    """Load the model and its preprocessing settings saved by the notebook (section 4.8)."""
    return joblib.load(path)


def prepare_features(pets: pd.DataFrame, bundle: dict) -> pd.DataFrame:
    """Turn raw pet details (same columns as train.csv) into the model's input columns.

    This is the same function as in notebook section 4.9.
    """
    X = pets.copy()
    # cleaning rules from Part 1
    name = X.get("Name", pd.Series("", index=X.index)).fillna("").astype(str).str.strip().str.lower()
    X["has_name"] = (~name.isin(NO_NAME)).astype(int)
    X["Age"] = X["Age"].clip(upper=180)
    X["Fee"] = X["Fee"].clip(upper=bundle["fee_cap"])
    fix = (X["Breed1"] == 0) & (X["Breed2"] != 0)
    X.loc[fix, "Breed1"] = X.loc[fix, "Breed2"]
    X.loc[fix, "Breed2"] = 0
    X.loc[X["Breed2"] == X["Breed1"], "Breed2"] = 0
    # feature engineering from Part 3
    X["desc_length"] = X.get("Description", pd.Series("", index=X.index)).fillna("").astype(str).str.split().str.len()
    X["is_free"] = (X["Fee"] == 0).astype(int)
    X["is_group"] = (X["Quantity"] > 1).astype(int)
    X["has_video"] = (X["VideoAmt"] > 0).astype(int)
    X["num_colors"] = (X[["Color1", "Color2", "Color3"]] > 0).sum(axis=1)
    X["is_mixed_breed"] = ((X["Breed1"] == 307) | (X["Breed2"] != 0)).astype(int)
    # encoding and scaling, using what was learned from the training set
    X = X[bundle["feature_cols"]].copy()
    X["Breed1"] = X["Breed1"].where(X["Breed1"].isin(bundle["top_breeds"]), 0)
    X = pd.get_dummies(X, columns=bundle["nominal_cols"], dtype=int)
    X = X.reindex(columns=bundle["model_columns"], fill_value=0)
    X[bundle["numeric_cols"]] = bundle["scaler"].transform(X[bundle["numeric_cols"]])
    return X


def predict_pet(pet: dict, bundle: dict) -> dict:
    """Predict the adoption speed of one pet given as a dictionary of raw details."""
    X = prepare_features(pd.DataFrame([pet]), bundle)
    model = bundle["model"]
    pred_class = int(model.predict(X)[0])
    probabilities = model.predict_proba(X)[0]
    return {
        "adoption_speed": pred_class,
        "label": bundle["labels"][pred_class],
        "probabilities": {bundle["labels"][int(c)]: round(float(p), 3)
                          for c, p in zip(model.classes_, probabilities)},
    }
