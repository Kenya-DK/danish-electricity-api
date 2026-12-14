import asyncio
import json
import logging
import os
import sqlite3
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("electricity-api")

TZ = ZoneInfo("Europe/Copenhagen")
API_URL = "https://api.energidataservice.dk/dataset/DayAheadPrices"
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "electricity.sqlite3"
AREA = os.getenv("PRICE_AREA", "DK2").upper()
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "900"))
INVOICE_TOTAL = float(os.getenv("INVOICE_TOTAL_DKK", "463.21"))
INVOICE_KWH = float(os.getenv("INVOICE_KWH", "151"))
INVOICE_PERIOD = os.getenv("INVOICE_PERIOD", "2026-10")
SUPPLIER = os.getenv("SUPPLIER_NAME", "Andel Energi")
SUPPLIER_MARKUP = float(os.getenv("SUPPLIER_MARKUP_DKK", "0.1173"))
VAT_RATE = float(os.getenv("VAT_RATE", "0.25"))
ELAFGIFT = float(os.getenv("ELAFGIFT_DKK", "0.008"))
TARIFF_LOW = float(os.getenv("NET_TARIFF_LOW_DKK", "0.29"))
TARIFF_HIGH = float(os.getenv("NET_TARIFF_HIGH_DKK", "0.55"))
TARIFF_PEAK = float(os.getenv("NET_TARIFF_PEAK_DKK", "1.35"))


def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prices (
                time_dk TEXT NOT NULL,
                area TEXT NOT NULL,
                price_dkk_mwh REAL NOT NULL,
                price_dkk_kwh REAL NOT NULL,
                fetched_at TEXT NOT NULL,
                PRIMARY KEY (time_dk, area)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS fetch_status (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                last_success TEXT,
                last_error TEXT,
                record_count INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            INSERT OR IGNORE INTO fetch_status (id, record_count)
            VALUES (1, 0)
        """)


def fetch_remote_prices(area: str, days: int = 2):
    today = datetime.now(TZ).date()
    params = {
        "start": today.isoformat(),
        "end": (today + timedelta(days=days)).isoformat(),
        "filter": json.dumps({"PriceArea": [area]}),
        "columns": "TimeDK,PriceArea,DayAheadPriceDKK",
        "sort": "TimeDK asc",
        "limit": 0,
    }
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url, headers={"User-Agent": "DanishElectricityAPI/1.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))

    now = datetime.now(TZ).isoformat()
    records = []
    for item in payload.get("records", []):
        raw = item.get("DayAheadPriceDKK")
        if raw is None:
            continue
        mwh = float(raw)
        records.append({
            "time": item["TimeDK"],
            "area": item["PriceArea"],
            "price_dkk_mwh": mwh,
            "price_dkk_kwh": mwh / 1000,
            "fetched_at": now,
        })
    return records


def refresh_prices():
    try:
        records = fetch_remote_prices(AREA)
        with db() as conn:
            conn.executemany("""
                INSERT INTO prices
                (time_dk, area, price_dkk_mwh, price_dkk_kwh, fetched_at)
                VALUES (:time, :area, :price_dkk_mwh, :price_dkk_kwh, :fetched_at)
                ON CONFLICT(time_dk, area) DO UPDATE SET
                    price_dkk_mwh=excluded.price_dkk_mwh,
                    price_dkk_kwh=excluded.price_dkk_kwh,
                    fetched_at=excluded.fetched_at
            """, records)
            conn.execute("""
                UPDATE fetch_status
                SET last_success=?, last_error=NULL, record_count=?
                WHERE id=1
            """, (datetime.now(TZ).isoformat(), len(records)))
        log.info("Updated %s prices for %s", len(records), AREA)
        return len(records)
    except Exception as exc:
        log.exception("Price refresh failed")
        with db() as conn:
            conn.execute(
                "UPDATE fetch_status SET last_error=? WHERE id=1",
                (str(exc),)
            )
        return 0


async def poller():
    while True:
        await asyncio.to_thread(refresh_prices)
        await asyncio.sleep(POLL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    task = asyncio.create_task(poller())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title="Danish Electricity API",
    description="Local API for Danish day-ahead electricity prices and bill-based cost estimates.",
    version="1.0.0",
    lifespan=lifespan,
)


def get_prices(start: str, end: str, area: str):
    with db() as conn:
        rows = conn.execute("""
            SELECT time_dk, area, price_dkk_mwh, price_dkk_kwh, fetched_at
            FROM prices
            WHERE area=? AND substr(time_dk, 1, 10) >= ?
              AND substr(time_dk, 1, 10) < ?
            ORDER BY time_dk
        """, (area, start, end)).fetchall()
    return [dict(row) for row in rows]


def average_price():
    if INVOICE_KWH <= 0:
        return None
    return INVOICE_TOTAL / INVOICE_KWH


def net_tariff(when: datetime) -> float:
    # ponytail: Radius Elnet schedule, same all days. Add per-weekday table if supplier/net changes.
    hour = when.astimezone(TZ).hour
    if hour < 6:
        return TARIFF_LOW
    if 17 <= hour < 21:
        return TARIFF_PEAK
    return TARIFF_HIGH


def all_in_price(spot_dkk_kwh: float, when: datetime) -> dict:
    vat = 1 + VAT_RATE
    tariff = net_tariff(when)
    energy = (spot_dkk_kwh + SUPPLIER_MARKUP) * vat
    grid = (tariff + ELAFGIFT) * vat
    return {
        "price_dkk_kwh": round(energy + grid, 6),
        "spot_dkk_kwh": round(spot_dkk_kwh, 6),
        "supplier_markup_dkk_kwh": SUPPLIER_MARKUP,
        "net_tariff_dkk_kwh": tariff,
        "elafgift_dkk_kwh": ELAFGIFT,
        "vat_rate": VAT_RATE,
        "breakdown_dkk_kwh": {
            "energy_incl_vat": round(energy, 6),
            "grid_incl_vat": round(grid, 6),
        },
    }


@app.get("/")
def root():
    return {
        "name": "Danish Electricity API",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health")
def health():
    with db() as conn:
        status = conn.execute(
            "SELECT last_success, last_error, record_count FROM fetch_status WHERE id=1"
        ).fetchone()
    return {
        "status": "ok" if status and status["last_success"] else "starting",
        "area": AREA,
        "last_success": status["last_success"] if status else None,
        "last_error": status["last_error"] if status else None,
        "last_record_count": status["record_count"] if status else 0,
    }


@app.get("/api/prices/today")
def prices_today(area: str = Query(default=AREA, pattern="^(DK1|DK2)$")):
    today = datetime.now(TZ).date()
    return {"area": area, "date": today.isoformat(),
            "unit": "DKK/kWh", "prices": get_prices(today.isoformat(),
            (today + timedelta(days=1)).isoformat(), area)}


@app.get("/api/prices/tomorrow")
def prices_tomorrow(area: str = Query(default=AREA, pattern="^(DK1|DK2)$")):
    tomorrow = datetime.now(TZ).date() + timedelta(days=1)
    return {"area": area, "date": tomorrow.isoformat(),
            "unit": "DKK/kWh", "prices": get_prices(tomorrow.isoformat(),
            (tomorrow + timedelta(days=1)).isoformat(), area)}


@app.get("/api/prices")
def prices_range(
    start: date,
    end: date,
    area: str = Query(default=AREA, pattern="^(DK1|DK2)$"),
):
    if end <= start or (end - start).days > 31:
        raise HTTPException(400, "end must be after start; maximum range is 31 days")
    return {"area": area, "unit": "DKK/kWh",
            "prices": get_prices(start.isoformat(), (end + timedelta(days=1)).isoformat(), area)}


def current_price_row(area: str):
    now = datetime.now(TZ)
    rows = get_prices(now.date().isoformat(),
                      (now.date() + timedelta(days=1)).isoformat(), area)
    if not rows:
        raise HTTPException(503, "No prices available yet")
    # Energinet timestamps are local Danish delivery intervals.
    current = None
    stamp = None
    for row in rows:
        row_stamp = datetime.fromisoformat(row["time_dk"])
        if row_stamp.tzinfo is None:
            row_stamp = row_stamp.replace(tzinfo=TZ)
        if row_stamp <= now:
            current = row
            stamp = row_stamp
        else:
            break
    if current is None:
        current = rows[0]
        stamp = datetime.fromisoformat(rows[0]["time_dk"]).replace(tzinfo=TZ)
    return current, stamp


@app.get("/api/prices/current")
def current_price(area: str = Query(default=AREA, pattern="^(DK1|DK2)$")):
    row, stamp = current_price_row(area)
    return {**row, "all_in": all_in_price(row["price_dkk_kwh"], stamp)}


@app.get("/api/prices/current/all-in")
def current_all_in_price(area: str = Query(default=AREA, pattern="^(DK1|DK2)$")):
    row, stamp = current_price_row(area)
    return {
        "area": area,
        "time_dk": row["time_dk"],
        "unit": "DKK/kWh",
        **all_in_price(row["price_dkk_kwh"], stamp),
    }


@app.get("/api/prices/summary")
def price_summary(area: str = Query(default=AREA, pattern="^(DK1|DK2)$")):
    today = datetime.now(TZ).date()
    rows = get_prices(today.isoformat(),
                      (today + timedelta(days=2)).isoformat(), area)
    if not rows:
        raise HTTPException(503, "No prices available yet")
    return {
        "area": area,
        "unit": "DKK/kWh",
        "count": len(rows),
        "average_spot_price": sum(x["price_dkk_kwh"] for x in rows) / len(rows),
        "cheapest": min(rows, key=lambda x: x["price_dkk_kwh"]),
        "most_expensive": max(rows, key=lambda x: x["price_dkk_kwh"]),
    }


@app.get("/api/cost/average")
def average_cost(energy_kwh: float = Query(ge=0)):
    rate = average_price()
    return {
        "supplier": SUPPLIER,
        "invoice_period": INVOICE_PERIOD,
        "invoice_total_dkk": INVOICE_TOTAL,
        "invoice_consumption_kwh": INVOICE_KWH,
        "average_all_in_price_dkk_kwh": round(rate, 6),
        "energy_kwh": energy_kwh,
        "estimated_cost_dkk": round(energy_kwh * rate, 2),
        "method": "Last invoice total divided by total household kWh; includes fixed subscriptions allocated per kWh.",
        "note": "This is an average based on the configured invoice, not a live marginal tariff.",
    }


@app.post("/api/admin/refresh")
async def manual_refresh():
    count = await asyncio.to_thread(refresh_prices)
    if count == 0:
        raise HTTPException(502, "Could not refresh prices; check /health")
    return {"updated": count, "area": AREA}


@app.get("/api/config")
def config():
    return {
        "area": AREA,
        "supplier": SUPPLIER,
        "invoice_period": INVOICE_PERIOD,
        "invoice_total_dkk": INVOICE_TOTAL,
        "invoice_consumption_kwh": INVOICE_KWH,
        "average_all_in_price_dkk_kwh": round(average_price(), 6),
        "poll_seconds": POLL_SECONDS,
        "supplier_markup_dkk_kwh": SUPPLIER_MARKUP,
        "vat_rate": VAT_RATE,
        "elafgift_dkk_kwh": ELAFGIFT,
        "net_tariffs_dkk_kwh": {
            "low": TARIFF_LOW,
            "high": TARIFF_HIGH,
            "peak": TARIFF_PEAK,
        },
    }
