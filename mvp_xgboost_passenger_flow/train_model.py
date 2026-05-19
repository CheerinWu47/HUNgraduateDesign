import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error
from xgboost import XGBRegressor

from run_mvp import RANDOM_SEED, generate_training_frame


FEATURE_COLS = [
    "station_lat",
    "station_lon",
    "first_bus_hour",
    "last_bus_hour",
    "avg_departure_interval_min",
    "year",
    "month",
    "day",
    "hour",
    "minute",
    "weekday",
    "is_weekend",
    "is_holiday",
    "school_break",
    "mall_promo",
    "temperature",
    "rainfall_mm",
    "visibility_km",
    "weather_warning_level",
    "has_event",
    "seat_capacity",
    "presale_tickets",
    "expected_attendees",
    "distance_to_station_m",
    "lag_1h",
    "lag_24h",
    "lag_168h",
    "rolling_mean_6h",
    "rolling_mean_24h",
    "rolling_std_24h",
    "station_id_code",
    "line_id_code",
    "event_type_code",
]


def _build_code_maps(all_data: pd.DataFrame) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    station_map = {
        value: idx
        for idx, value in enumerate(all_data["station_id"].astype("category").cat.categories)
    }
    line_map = {
        value: idx
        for idx, value in enumerate(all_data["line_id"].astype("category").cat.categories)
    }
    event_map = {
        value: idx
        for idx, value in enumerate(all_data["event_type"].astype("category").cat.categories)
    }
    return station_map, line_map, event_map


def main() -> None:
    print("Generating synthetic dataset for offline training...")
    df = generate_training_frame()

    split_point = pd.Timestamp("2025-09-01")
    train_df = df[df["timestamp"] < split_point].copy()
    test_df = df[df["timestamp"] >= split_point].copy()
    all_data = pd.concat([train_df, test_df], axis=0)

    station_map, line_map, event_map = _build_code_maps(all_data)
    all_data["station_id_code"] = all_data["station_id"].map(station_map).astype(int)
    all_data["line_id_code"] = all_data["line_id"].map(line_map).astype(int)
    all_data["event_type_code"] = all_data["event_type"].map(event_map).astype(int)

    train_df = all_data[all_data["timestamp"] < split_point].copy()
    test_df = all_data[all_data["timestamp"] >= split_point].copy()

    X_train = train_df[FEATURE_COLS]
    y_train = train_df["target_flow"]
    X_test = test_df[FEATURE_COLS]
    y_test = test_df["target_flow"]

    model = XGBRegressor(
        n_estimators=280,
        max_depth=7,
        learning_rate=0.05,
        subsample=0.9,
        colsample_bytree=0.9,
        objective="reg:squarederror",
        random_state=RANDOM_SEED,
    )
    model.fit(X_train, y_train)

    pred = model.predict(X_test)
    mae = mean_absolute_error(y_test, pred)
    rmse = mean_squared_error(y_test, pred) ** 0.5
    mape = np.mean(np.abs((y_test - pred) / np.maximum(y_test, 1e-6))) * 100

    artifacts_dir = Path("model_artifacts")
    artifacts_dir.mkdir(exist_ok=True)

    bundle_path = artifacts_dir / "xgb_passenger_flow_bundle.joblib"
    metadata_path = artifacts_dir / "xgb_passenger_flow_metadata.json"

    joblib.dump(
        {
            "model": model,
            "feature_cols": FEATURE_COLS,
            "station_code_map": station_map,
            "line_code_map": line_map,
            "event_code_map": event_map,
            "metrics": {"mae": float(mae), "rmse": float(rmse), "mape": float(mape)},
        },
        bundle_path,
    )

    metadata = {
        "bundle_path": str(bundle_path),
        "feature_count": len(FEATURE_COLS),
        "metrics": {"mae": float(mae), "rmse": float(rmse), "mape": float(mape)},
        "known_station_count": len(station_map),
        "known_line_count": len(line_map),
        "known_event_type_count": len(event_map),
    }
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    print("Training completed.")
    print(f"MAE={mae:.4f}, RMSE={rmse:.4f}, MAPE={mape:.2f}%")
    print(f"Saved model bundle to: {bundle_path}")
    print(f"Saved metadata to: {metadata_path}")


if __name__ == "__main__":
    main()
