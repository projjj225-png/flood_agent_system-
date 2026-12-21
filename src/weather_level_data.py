"""Hourly Open-Meteo inputs shared by training and independent weather inference."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from src.weather_agent import LATITUDE, LONGITUDE, TIMEZONE, BASE_URL

IST = timezone(timedelta(hours=5, minutes=30))
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "weather_level"
OUT = ROOT / "outputs" / "weather_level"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
SITES = {"upper_anicut": (LATITUDE, LONGITUDE), "musiri": (10.93805556, 78.44027778)}
SOIL = "soil_moisture_0_to_7cm"
VARS = ["temperature_2m", "relative_humidity_2m", "precipitation", "rain", SOIL]


def fetch(site, year=None):
    lat, lon = SITES[site]
    variables = VARS if site == "upper_anicut" else ["rain"]
    params = dict(latitude=lat, longitude=lon, hourly=",".join(variables),
                  timezone=TIMEZONE, timeformat="unixtime")
    if year:
        params.update(start_date=f"{year}-01-01", end_date=f"{year}-12-31", models="era5_seamless")
    else:
        params.update(past_days=6, forecast_days=3)
    with requests.Session() as session:
        if year:
            session.mount("https://", HTTPAdapter(max_retries=Retry(
                total=3, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504])))
        response = session.get(ARCHIVE if year else BASE_URL, params=params, timeout=(8, 100 if year else 15))
        response.raise_for_status()
        doc = response.json()
    if (doc.get("utc_offset_seconds") != 19800 or abs(doc["latitude"]-lat)>.25
            or abs(doc["longitude"]-lon)>.25):
        raise ValueError("Unexpected Open-Meteo grid or time zone")
    h = doc["hourly"]
    for key in variables:
        if len(h[key]) != len(h["time"]) or not any(v is not None for v in h[key]):
            raise ValueError(f"Missing {key} at {site}")
    doc["query"] = response.url
    doc["retrieved_at"] = datetime.now(IST).isoformat()
    return doc


def download():
    DATA.mkdir(parents=True, exist_ok=True)
    for year in range(2021, 2026):
        for site in SITES:
            path = DATA / f"{site}_{year}.json"
            if not path.exists():
                doc = fetch(site, year)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(doc), encoding="utf8")
                tmp.replace(path)
                print(path.name, len(doc["hourly"]["time"]), flush=True)


if __name__ == "__main__":
    download()
