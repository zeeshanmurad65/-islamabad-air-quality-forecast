# src/backfill.py
import time
import requests
import pandas as pd
from pathlib import Path

LAT, LON = 33.68, 73.05
TZ = "Asia/Karachi"
CSV = Path("data/raw/islamabad_aqi.csv")

START_DATE = "2023-01-01"   # air quality history is reliable from 2022 onward

AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WX_URL = "https://archive-api.open-meteo.com/v1/archive"

AQ_VARS = ["pm2_5", "pm10", "nitrogen_dioxide", "sulphur_dioxide",
           "ozone", "carbon_monoxide", "us_aqi"]
WX_VARS = ["temperature_2m", "relative_humidity_2m", "wind_speed_10m",
           "surface_pressure", "precipitation"]


def fetch_chunk(url, variables, start, end, retries=4):
    params = {"latitude": LAT, "longitude": LON,
              "hourly": ",".join(variables),
              "start_date": start, "end_date": end,
              "timezone": TZ}
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            break
        except requests.RequestException as e:
            if attempt == retries:
                raise
            wait = 10 * attempt
            print(f"Attempt {attempt} failed ({type(e).__name__}), retrying in {wait}s")
            time.sleep(wait)
    df = pd.DataFrame(r.json()["hourly"])
    df["time"] = pd.to_datetime(df["time"])
    return df


def month_ranges(start, end):
    """Yield (start, end) date strings, one per calendar month."""
    cur = pd.Timestamp(start)
    last = pd.Timestamp(end)
    while cur <= last:
        month_end = min(cur + pd.offsets.MonthEnd(0), last)
        yield cur.strftime("%Y-%m-%d"), month_end.strftime("%Y-%m-%d")
        cur = month_end + pd.Timedelta(days=1)


def main():
    today = pd.Timestamp.now(tz=TZ).tz_localize(None).normalize()
    end_date = today - pd.Timedelta(days=1)   # yesterday

    chunks = []
    for start, end in month_ranges(START_DATE, end_date):
        try:
            aq = fetch_chunk(AQ_URL, AQ_VARS, start, end)
            wx = fetch_chunk(WX_URL, WX_VARS, start, end)
        except requests.HTTPError as e:
            print(f"Skipping {start} to {end}: {e}")
            continue
        merged = aq.merge(wx, on="time", how="inner")
        chunks.append(merged)
        print(f"{start} to {end}: {len(merged)} rows")
        time.sleep(1)   # be polite to the free API

    if not chunks:
        print("Nothing downloaded.")
        return

    new = pd.concat(chunks)

    # keep only finished hours
    now = pd.Timestamp.now(tz=TZ).tz_localize(None).floor("h")
    new = new[new["time"] < now]

    CSV.parent.mkdir(parents=True, exist_ok=True)
    if CSV.exists():
        old = pd.read_csv(CSV, parse_dates=["time"])
        new = pd.concat([old, new])

    # old rows (from the daily collector) win over backfilled ones
    new = (new.drop_duplicates(subset="time", keep="first")
              .sort_values("time"))
    new.to_csv(CSV, index=False)
    print(f"Saved {len(new)} rows: {new['time'].min()} to {new['time'].max()}")


if __name__ == "__main__":
    main()