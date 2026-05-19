from pathlib import Path
from typing import Any

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException


ARTIFACT_PATH = Path("model_artifacts/xgb_passenger_flow_bundle.joblib")

app = FastAPI(title="XGBoost Passenger Flow API", version="1.0.0")


def _to_float(payload: dict[str, Any], key: str) -> float:
    if key not in payload:
        raise HTTPException(status_code=400, detail=f"Missing required field: {key}")
    try:
        return float(payload[key])
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"Field {key} must be numeric") from None


def _to_int(payload: dict[str, Any], key: str) -> int:
    if key not in payload:
        raise HTTPException(status_code=400, detail=f"Missing required field: {key}")
    try:
        return int(payload[key])
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"Field {key} must be integer-like") from None


@app.on_event("startup")
def load_artifact() -> None:
    if not ARTIFACT_PATH.exists():
        raise RuntimeError(
            f"Model artifact not found at {ARTIFACT_PATH}. Run `python train_model.py` first."
        )
    bundle = joblib.load(ARTIFACT_PATH)
    app.state.model = bundle["model"]
    app.state.feature_cols = bundle["feature_cols"]
    app.state.station_map = bundle["station_code_map"]
    app.state.line_map = bundle["line_code_map"]
    app.state.event_map = bundle["event_code_map"]
    app.state.metrics = bundle["metrics"]


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "artifact_path": str(ARTIFACT_PATH), "offline_metrics": app.state.metrics}


@app.get("/sample-payload")
def sample_payload() -> dict[str, Any]:
    return {
        "station_id": "S01",
        "line_id": "L1",
        "event_type": "concert",
        "station_lat": 28.15,
        "station_lon": 112.95,
        "first_bus_hour": 6,
        "last_bus_hour": 23,
        "avg_departure_interval_min": 8,
        "year": 2026,
        "month": 5,
        "day": 6,
        "hour": 19,
        "minute": 0,
        "weekday": 2,
        "is_weekend": 0,
        "is_holiday": 0,
        "school_break": 0,
        "mall_promo": 0,
        "temperature": 27.0,
        "rainfall_mm": 1.5,
        "visibility_km": 8.2,
        "weather_warning_level": 0,
        "has_event": 1,
        "seat_capacity": 12000,
        "presale_tickets": 9800,
        "expected_attendees": 10500,
        "distance_to_station_m": 450.0,
        "lag_1h": 86.0,
        "lag_24h": 92.0,
        "lag_168h": 88.0,
        "rolling_mean_6h": 84.5,
        "rolling_mean_24h": 79.2,
        "rolling_std_24h": 10.4,
    }


@app.post("/predict")
def predict(payload: dict[str, Any]) -> dict[str, Any]:
    station_id = str(payload.get("station_id", "S01"))
    line_id = str(payload.get("line_id", "L1"))
    event_type = str(payload.get("event_type", "none"))

    station_id_code = app.state.station_map.get(station_id, 0)
    line_id_code = app.state.line_map.get(line_id, 0)
    event_type_code = app.state.event_map.get(event_type, app.state.event_map.get("none", 0))

    row = {
        "station_lat": _to_float(payload, "station_lat"),
        "station_lon": _to_float(payload, "station_lon"),
        "first_bus_hour": _to_int(payload, "first_bus_hour"),
        "last_bus_hour": _to_int(payload, "last_bus_hour"),
        "avg_departure_interval_min": _to_float(payload, "avg_departure_interval_min"),
        "year": _to_int(payload, "year"),
        "month": _to_int(payload, "month"),
        "day": _to_int(payload, "day"),
        "hour": _to_int(payload, "hour"),
        "minute": _to_int(payload, "minute"),
        "weekday": _to_int(payload, "weekday"),
        "is_weekend": _to_int(payload, "is_weekend"),
        "is_holiday": _to_int(payload, "is_holiday"),
        "school_break": _to_int(payload, "school_break"),
        "mall_promo": _to_int(payload, "mall_promo"),
        "temperature": _to_float(payload, "temperature"),
        "rainfall_mm": _to_float(payload, "rainfall_mm"),
        "visibility_km": _to_float(payload, "visibility_km"),
        "weather_warning_level": _to_int(payload, "weather_warning_level"),
        "has_event": _to_int(payload, "has_event"),
        "seat_capacity": _to_float(payload, "seat_capacity"),
        "presale_tickets": _to_float(payload, "presale_tickets"),
        "expected_attendees": _to_float(payload, "expected_attendees"),
        "distance_to_station_m": _to_float(payload, "distance_to_station_m"),
        "lag_1h": _to_float(payload, "lag_1h"),
        "lag_24h": _to_float(payload, "lag_24h"),
        "lag_168h": _to_float(payload, "lag_168h"),
        "rolling_mean_6h": _to_float(payload, "rolling_mean_6h"),
        "rolling_mean_24h": _to_float(payload, "rolling_mean_24h"),
        "rolling_std_24h": _to_float(payload, "rolling_std_24h"),
        "station_id_code": station_id_code,
        "line_id_code": line_id_code,
        "event_type_code": event_type_code,
    }

    x = pd.DataFrame([row])[app.state.feature_cols]
    predicted_flow = float(app.state.model.predict(x)[0])
    return {
        "predicted_flow": predicted_flow,
        "station_id": station_id,
        "line_id": line_id,
        "event_type": event_type,
    }
