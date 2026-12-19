from __future__ import annotations

import io
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

from app.config import ROOT

CACHE_DIR = ROOT / "data" / "market"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
}
_NSE_LIST = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
_BSE_LIST = "https://www.bseindia.com/downloads/Help/file/scrip.zip"
_LOOKBACK_DAYS = 740
_lock = threading.Lock()
_nse_rows: pd.DataFrame | None = None
_bse_rows: pd.DataFrame | None = None
_nse_bars: pd.DataFrame | None = None
_bse_bars: pd.DataFrame | None = None
_listings_day: date | None = None
_bars_day: date | None = None


class ExchangeDataError(Exception):
    pass


def nse_listings() -> pd.DataFrame:
    global _nse_rows, _listings_day
    with _lock:
        if _nse_rows is None or _listings_day != date.today():
            _nse_rows = _load_nse_listings()
            _listings_day = date.today()
        return _nse_rows


def bse_listings() -> pd.DataFrame:
    global _bse_rows, _listings_day
    with _lock:
        if _bse_rows is None or _listings_day != date.today():
            _bse_rows = _load_bse_listings()
            _listings_day = date.today()
        return _bse_rows


def nse_history(symbol: str) -> pd.DataFrame:
    code = _plain_symbol(symbol)
    bars = _nse_bar_index()
    return _slice_history(bars, code, f"{code}.NS")


def bse_history(symbol: str) -> pd.DataFrame:
    code = _plain_symbol(symbol)
    bars = _bse_bar_index()
    return _slice_history(bars, code, f"{code}.BO")


def _plain_symbol(symbol: str) -> str:
    text = (symbol or "").strip().upper()
    if text.endswith((".NS", ".BO")):
        text = text[:-3]
    return text


def _slice_history(bars: pd.DataFrame, code: str, label: str) -> pd.DataFrame:
    if bars is None or bars.empty or not code:
        raise ExchangeDataError(f"No daily prices came back for {label}.")
    frame = bars.loc[bars["symbol"] == code, ["date", "open", "high", "low", "close", "volume"]].copy()
    frame = frame.dropna(subset=["close", "date"])
    frame = frame[frame["close"] > 0].sort_values("date").drop_duplicates("date")
    if frame.empty:
        raise ExchangeDataError(f"No daily prices came back for {label}.")
    return frame.reset_index(drop=True)


def _load_nse_listings() -> pd.DataFrame:
    path = CACHE_DIR / "nse" / "EQUITY_L.csv"
    raw = _cached_bytes(path, _NSE_LIST, refresh_today=True)
    frame = pd.read_csv(io.BytesIO(raw))
    frame.columns = [str(column).strip() for column in frame.columns]
    rows = pd.DataFrame(
        {
            "symbol": frame["SYMBOL"].astype(str).str.strip().str.upper(),
            "name": frame["NAME OF COMPANY"].astype(str).str.strip(),
            "isin": frame["ISIN NUMBER"].astype(str).str.strip().str.upper(),
            "series": frame["SERIES"].astype(str).str.strip().str.upper(),
        }
    )
    rows = rows[rows["symbol"].ne("") & rows["isin"].ne("")]
    preferred = rows[rows["series"].eq("EQ")]
    chosen = preferred if not preferred.empty else rows
    return chosen.drop_duplicates("isin").drop_duplicates("symbol").reset_index(drop=True)


def _load_bse_listings() -> pd.DataFrame:
    path = CACHE_DIR / "bse" / "scrip.csv"
    if not _fresh(path):
        archive = _download(_BSE_LIST)
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            names = [name for name in bundle.namelist() if "BSE_EQ_SCRIP" in name.upper() and name.lower().endswith(".csv")]
            if not names:
                raise ExchangeDataError("The BSE scrip list did not include an equity file.")
            raw = bundle.read(sorted(names)[-1])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    else:
        raw = path.read_bytes()
    frame = pd.read_csv(io.BytesIO(raw), low_memory=False)
    frame.columns = [str(column).strip() for column in frame.columns]
    rows = pd.DataFrame(
        {
            "symbol": frame["TckrSymb"].astype(str).str.strip().str.upper(),
            "name": frame["FinInstrmNm"].astype(str).str.strip(),
            "isin": frame["ISIN"].astype(str).str.strip().str.upper(),
            "code": pd.to_numeric(frame["FinInstrmId"], errors="coerce"),
        }
    )
    rows = rows[rows["symbol"].ne("") & rows["isin"].str.startswith("INE") & ~rows["symbol"].str.endswith("#")]
    rows = rows.sort_values("code").drop_duplicates("isin").drop_duplicates("symbol")
    return rows.reset_index(drop=True)


def _nse_bar_index() -> pd.DataFrame:
    global _nse_bars, _bars_day
    with _lock:
        if _nse_bars is None or _bars_day != date.today():
            _nse_bars = _build_index("nse", _nse_url, _read_nse_bhav)
            _bars_day = date.today()
        return _nse_bars


def _bse_bar_index() -> pd.DataFrame:
    global _bse_bars, _bars_day
    with _lock:
        if _bse_bars is None or _bars_day != date.today():
            _bse_bars = _build_index("bse", _bse_url, _read_bse_bhav)
            _bars_day = date.today()
        return _bse_bars


def _build_index(exchange: str, url_for, reader) -> pd.DataFrame:
    folder = CACHE_DIR / exchange / "bhav"
    folder.mkdir(parents=True, exist_ok=True)
    days = _candidate_days()
    missing = [day for day in days if not _day_known(folder, day)]
    if missing:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda day: _store_day(folder, day, url_for(day)), missing))
    frames = []
    for day in days:
        path = folder / f"{day.isoformat()}.csv"
        if not path.exists():
            continue
        try:
            frames.append(reader(path.read_bytes(), day))
        except Exception:
            continue
    if not frames:
        raise ExchangeDataError(f"No {exchange.upper()} daily files were available.")
    return pd.concat(frames, ignore_index=True)


def _candidate_days() -> list[date]:
    end = date.today()
    start = end - timedelta(days=_LOOKBACK_DAYS)
    days = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _day_known(folder: Path, day: date) -> bool:
    stamp = folder / f"{day.isoformat()}.csv"
    missing = folder / f"{day.isoformat()}.missing"
    if stamp.exists():
        return day < date.today() or _fresh(stamp)
    if missing.exists() and day < date.today() - timedelta(days=3):
        return True
    return False


def _store_day(folder: Path, day: date, url: str) -> None:
    path = folder / f"{day.isoformat()}.csv"
    missing = folder / f"{day.isoformat()}.missing"
    try:
        response = requests.get(url, headers=_HEADERS, timeout=30)
    except requests.RequestException:
        return
    body = response.content or b""
    if response.status_code != 200 or not _looks_like_csv(body):
        if day < date.today() - timedelta(days=3):
            missing.write_text("missing", encoding="utf-8")
        if path.exists() and day >= date.today() - timedelta(days=3):
            return
        return
    path.write_bytes(body)
    if missing.exists():
        missing.unlink()


def _looks_like_csv(body: bytes) -> bool:
    start = body.lstrip()[:40].upper()
    return start.startswith(b"SYMBOL") or start.startswith(b"TRADDT")


def _nse_url(day: date) -> str:
    return f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{day.strftime('%d%m%Y')}.csv"


def _bse_url(day: date) -> str:
    return (
        "https://www.bseindia.com/download/BhavCopy/Equity/"
        f"BhavCopy_BSE_CM_0_0_0_{day.strftime('%Y%m%d')}_F_0000.CSV"
    )


def _read_nse_bhav(raw: bytes, day: date) -> pd.DataFrame:
    frame = pd.read_csv(io.BytesIO(raw))
    frame.columns = [str(column).strip() for column in frame.columns]
    frame["SERIES"] = frame["SERIES"].astype(str).str.strip().str.upper()
    frame["SYMBOL"] = frame["SYMBOL"].astype(str).str.strip().str.upper()
    equity = frame[frame["SERIES"].isin(["EQ", "BE", "SM", "ST"])].copy()
    equity["rank"] = equity["SERIES"].map({"EQ": 0, "BE": 1, "SM": 2, "ST": 3}).fillna(9)
    equity = equity.sort_values("rank").drop_duplicates("SYMBOL")
    return pd.DataFrame(
        {
            "date": day,
            "symbol": equity["SYMBOL"],
            "open": pd.to_numeric(equity["OPEN_PRICE"], errors="coerce"),
            "high": pd.to_numeric(equity["HIGH_PRICE"], errors="coerce"),
            "low": pd.to_numeric(equity["LOW_PRICE"], errors="coerce"),
            "close": pd.to_numeric(equity["CLOSE_PRICE"], errors="coerce"),
            "volume": pd.to_numeric(equity["TTL_TRD_QNTY"], errors="coerce").fillna(0),
        }
    )


def _read_bse_bhav(raw: bytes, day: date) -> pd.DataFrame:
    frame = pd.read_csv(io.BytesIO(raw))
    frame.columns = [str(column).strip() for column in frame.columns]
    frame["TckrSymb"] = frame["TckrSymb"].astype(str).str.strip().str.upper()
    equity = frame[frame["FinInstrmTp"].astype(str).str.strip().eq("STK")].copy()
    equity = equity.drop_duplicates("TckrSymb")
    return pd.DataFrame(
        {
            "date": day,
            "symbol": equity["TckrSymb"],
            "open": pd.to_numeric(equity["OpnPric"], errors="coerce"),
            "high": pd.to_numeric(equity["HghPric"], errors="coerce"),
            "low": pd.to_numeric(equity["LwPric"], errors="coerce"),
            "close": pd.to_numeric(equity["ClsPric"], errors="coerce"),
            "volume": pd.to_numeric(equity["TtlTradgVol"], errors="coerce").fillna(0),
        }
    )


def _cached_bytes(path: Path, url: str, refresh_today: bool) -> bytes:
    if path.exists() and (not refresh_today or _fresh(path)):
        return path.read_bytes()
    raw = _download(url)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return raw


def _fresh(path: Path) -> bool:
    if not path.exists():
        return False
    return date.fromtimestamp(path.stat().st_mtime) == date.today()


def _download(url: str) -> bytes:
    try:
        response = requests.get(url, headers=_HEADERS, timeout=40)
    except requests.RequestException as exc:
        raise ExchangeDataError(f"Exchange download failed: {exc}") from exc
    if response.status_code != 200 or not response.content:
        raise ExchangeDataError(f"Exchange download returned {response.status_code}.")
    return response.content
