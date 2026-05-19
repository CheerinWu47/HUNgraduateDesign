import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error
from xgboost import XGBRegressor


RANDOM_SEED = 42
np.random.seed(RANDOM_SEED)


@dataclass
class StationInfo:
    station_id: str
    line_id: str
    lat: float
    lon: float
    first_bus_hour: int
    last_bus_hour: int
    avg_departure_interval_min: int


def generate_station_base() -> list[StationInfo]:
    stations = []
    lines = ["L1", "L2", "L3", "L4", "L5"]
    for i in range(20):
        line_id = np.random.choice(lines)
        stations.append(
            StationInfo(
                station_id=f"S{i+1:02d}",
                line_id=line_id,
                lat=28.1 + np.random.uniform(-0.2, 0.2),
                lon=112.9 + np.random.uniform(-0.2, 0.2),
                first_bus_hour=np.random.choice([5, 6]),
                last_bus_hour=np.random.choice([22, 23]),
                avg_departure_interval_min=np.random.choice([5, 8, 10, 12]),
            )
        )
    return stations


def create_calendar(start: str = "2024-01-01", end: str = "2025-12-31 23:00:00") -> pd.DatetimeIndex:
    return pd.date_range(start=start, end=end, freq="h")


def generate_event_table() -> pd.DataFrame:
    event_types = ["concert", "sports", "expo"]
    venue_names = ["Arena_A", "Stadium_B", "Expo_Center_C", "Gym_D"]
    records = []

    for day in pd.date_range("2024-01-01", "2025-12-31", freq="D"):
        if np.random.rand() < 0.12:
            event_type = np.random.choice(event_types, p=[0.5, 0.3, 0.2])
            venue = np.random.choice(venue_names)
            seat_capacity = int(np.random.choice([3000, 5000, 8000, 12000, 18000]))
            presale_ratio = np.random.uniform(0.55, 1.00)
            presale_tickets = int(seat_capacity * presale_ratio)
            expected_attendees = int(presale_tickets * np.random.uniform(0.85, 1.05))
            start_hour = int(np.random.choice([10, 14, 16, 18, 19, 20]))
            duration_hours = int(np.random.choice([2, 3, 4, 5]))
            distance_to_station_m = float(np.random.uniform(200, 1200))

            records.append(
                {
                    "event_name": f"{event_type}_{day.strftime('%Y%m%d')}",
                    "venue_name": venue,
                    "event_type": event_type,
                    "event_date": day.date(),
                    "event_start_hour": start_hour,
                    "event_end_hour": min(start_hour + duration_hours, 23),
                    "seat_capacity": seat_capacity,
                    "presale_tickets": presale_tickets,
                    "expected_attendees": expected_attendees,
                    "distance_to_station_m": distance_to_station_m,
                }
            )

    return pd.DataFrame(records)


def _is_holiday(day: pd.Timestamp) -> int:
    # Simulate national holidays as Jan/May/Oct clusters + random public holidays.
    if (day.month == 1 and day.day <= 3) or (day.month == 5 and day.day <= 5) or (day.month == 10 and day.day <= 7):
        return 1
    return int(np.random.rand() < 0.03)


def _is_school_break(day: pd.Timestamp) -> int:
    return int(day.month in [1, 2, 7, 8])


def generate_training_frame() -> pd.DataFrame:
    stations = generate_station_base()
    calendar = create_calendar()
    events = generate_event_table()
    event_map = {
        (row["event_date"], row["event_start_hour"], row["event_end_hour"]): row
        for _, row in events.iterrows()
    }

    rows = []
    for st in stations:
        for ts in calendar:
            if ts.hour < st.first_bus_hour or ts.hour > st.last_bus_hour:
                continue

            weekday = ts.weekday()
            is_weekend = int(weekday >= 5)
            is_holiday = _is_holiday(ts)
            school_break = _is_school_break(ts)
            mall_promo = int(np.random.rand() < 0.05)

            # Weather (simulated from API-like fields)
            temperature = np.random.normal(23, 8)
            rainfall_mm = max(0.0, np.random.gamma(shape=1.2, scale=2.0) - 1.0)
            visibility_km = max(0.2, np.random.normal(9.0, 2.0) - 0.4 * rainfall_mm)
            weather_warning_level = int(rainfall_mm > 20) + int(rainfall_mm > 40)

            # Event impact matching by date and time window
            active_event = None
            for (event_date, start_h, end_h), e in event_map.items():
                if event_date == ts.date() and start_h <= ts.hour <= end_h:
                    active_event = e
                    break

            has_event = int(active_event is not None)
            if has_event:
                seat_capacity = active_event["seat_capacity"]
                presale_tickets = active_event["presale_tickets"]
                expected_attendees = active_event["expected_attendees"]
                distance_m = active_event["distance_to_station_m"]
                event_type = active_event["event_type"]
            else:
                seat_capacity = 0
                presale_tickets = 0
                expected_attendees = 0
                distance_m = 1500.0
                event_type = "none"

            # Base hourly passenger profile
            morning_peak = math.exp(-((ts.hour - 8) ** 2) / 4.0)
            evening_peak = math.exp(-((ts.hour - 18) ** 2) / 5.0)
            baseline = (
                65
                + 28 * morning_peak
                + 36 * evening_peak
                + 8 * (1 - is_weekend)
                - 4 * is_holiday
                + np.random.normal(0, 4)
            )

            # Event increment: stronger with attendees and closer stations
            event_boost = 0.0
            if has_event:
                distance_factor = max(0.1, 1 - distance_m / 1200.0)
                event_boost = (
                    0.003 * expected_attendees * distance_factor
                    + 0.0015 * presale_tickets * distance_factor
                )
                if event_type == "concert":
                    event_boost *= 1.15
                elif event_type == "sports":
                    event_boost *= 1.05

            # Weather and special date disturbance
            weather_penalty = 0.45 * rainfall_mm + 2.5 * weather_warning_level
            holiday_shift = 6 * is_holiday + 3 * school_break + 2 * mall_promo

            true_flow = max(
                3.0,
                baseline + event_boost - weather_penalty + holiday_shift + np.random.normal(0, 3),
            )

            rows.append(
                {
                    "station_id": st.station_id,
                    "line_id": st.line_id,
                    "station_lat": st.lat,
                    "station_lon": st.lon,
                    "first_bus_hour": st.first_bus_hour,
                    "last_bus_hour": st.last_bus_hour,
                    "avg_departure_interval_min": st.avg_departure_interval_min,
                    "timestamp": ts,
                    "year": ts.year,
                    "month": ts.month,
                    "day": ts.day,
                    "hour": ts.hour,
                    "minute": ts.minute,
                    "weekday": weekday,
                    "is_weekend": is_weekend,
                    "is_holiday": is_holiday,
                    "school_break": school_break,
                    "mall_promo": mall_promo,
                    "temperature": temperature,
                    "rainfall_mm": rainfall_mm,
                    "visibility_km": visibility_km,
                    "weather_warning_level": weather_warning_level,
                    "has_event": has_event,
                    "event_type": event_type,
                    "seat_capacity": seat_capacity,
                    "presale_tickets": presale_tickets,
                    "expected_attendees": expected_attendees,
                    "distance_to_station_m": distance_m,
                    "target_flow": true_flow,
                }
            )

    df = pd.DataFrame(rows).sort_values(["timestamp", "station_id"]).reset_index(drop=True)

    # Historical lag and rolling features (core for time series boosting)
    df["lag_1h"] = df.groupby("station_id")["target_flow"].shift(1)
    df["lag_24h"] = df.groupby("station_id")["target_flow"].shift(24)
    df["lag_168h"] = df.groupby("station_id")["target_flow"].shift(168)
    df["rolling_mean_6h"] = (
        df.groupby("station_id")["target_flow"].shift(1).rolling(6).mean().reset_index(level=0, drop=True)
    )
    df["rolling_mean_24h"] = (
        df.groupby("station_id")["target_flow"].shift(1).rolling(24).mean().reset_index(level=0, drop=True)
    )
    df["rolling_std_24h"] = (
        df.groupby("station_id")["target_flow"].shift(1).rolling(24).std().reset_index(level=0, drop=True)
    )

    # Remove initial rows that lack historical windows
    df = df.dropna().reset_index(drop=True)
    return df


def build_and_evaluate(df: pd.DataFrame) -> None:
    # Time-based split to avoid leakage
    split_point = pd.Timestamp("2025-09-01")
    train_df = df[df["timestamp"] < split_point].copy()
    test_df = df[df["timestamp"] >= split_point].copy()

    feature_cols = [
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

    # Label encoding for categorical fields in MVP
    all_data = pd.concat([train_df, test_df], axis=0)

    station_categories = all_data["station_id"].astype("category").cat.categories
    line_categories = all_data["line_id"].astype("category").cat.categories
    event_categories = all_data["event_type"].astype("category").cat.categories

    station_code_map = {v: i for i, v in enumerate(station_categories)}
    line_code_map = {v: i for i, v in enumerate(line_categories)}
    event_code_map = {v: i for i, v in enumerate(event_categories)}

    all_data["station_id_code"] = all_data["station_id"].map(station_code_map).astype(int)
    all_data["line_id_code"] = all_data["line_id"].map(line_code_map).astype(int)
    all_data["event_type_code"] = all_data["event_type"].map(event_code_map).astype(int)
    train_df = all_data[all_data["timestamp"] < split_point].copy()
    test_df = all_data[all_data["timestamp"] >= split_point].copy()

    X_train = train_df[feature_cols]
    y_train = train_df["target_flow"]
    X_test = test_df[feature_cols]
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

    print("=== MVP XGBoost Passenger Flow Forecast ===")
    print(f"Train rows: {len(train_df):,} | Test rows: {len(test_df):,}")
    print(f"MAE:  {mae:.4f}")
    print(f"RMSE: {rmse:.4f}")
    print(f"MAPE: {mape:.2f}%")

    importance = pd.DataFrame(
        {"feature": feature_cols, "importance": model.feature_importances_}
    )
    # Keep one row per feature and use plain line-by-line formatting for stable terminal output.
    top10 = (
        importance.drop_duplicates(subset=["feature"])
        .sort_values("importance", ascending=False)
        .head(10)
        .reset_index(drop=True)
    )
    print("\nTop 10 feature importances:")
    for i, row in top10.iterrows():
        print(f"{i+1:>2}. {row['feature']:<22} {row['importance']:.6f}")

    # One hardcoded online-like test case for terminal copy / API wrapping.
    hardcoded_case = {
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
    hardcoded_case["station_id_code"] = station_code_map.get(hardcoded_case["station_id"], 0)
    hardcoded_case["line_id_code"] = line_code_map.get(hardcoded_case["line_id"], 0)
    hardcoded_case["event_type_code"] = event_code_map.get(hardcoded_case["event_type"], event_code_map.get("none", 0))

    case_df = pd.DataFrame([hardcoded_case])
    case_pred = float(model.predict(case_df[feature_cols])[0])
    print("\nHardcoded test payload (for API wrapping):")
    print(hardcoded_case)
    print(f"Hardcoded case predicted_flow: {case_pred:.4f}")

    out_csv = "synthetic_passenger_flow_dataset.csv"
    try:
        df.to_csv(out_csv, index=False, encoding="utf-8-sig")
        print(f"\nSynthetic dataset saved to: {out_csv}")
    except PermissionError:
        fallback_csv = "synthetic_passenger_flow_dataset_new.csv"
        df.to_csv(fallback_csv, index=False, encoding="utf-8-sig")
        print(f"\n{out_csv} is in use, saved to fallback file: {fallback_csv}")


if __name__ == "__main__":
    print("Generating synthetic dataset...")
    data = generate_training_frame()
    build_and_evaluate(data)
