from datetime import date

import pandas as pd

from app.services.exchange import _read_bse_bhav, _read_nse_bhav, _slice_history
from app.services.resolve import resolve_isin, resolve_nse


NSE_BHAV = b"""SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER
DRREDDY, EQ, 18-Dec-2026, 1395.1, 1393.0, 1393.0, 1372.6, 1385.7, 1385.7, 1380.62, 2031559, 28048.01, 47929, 1034451, 50.92
DRREDDY, BE, 18-Dec-2026, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1
"""

BSE_BHAV = b"""TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4
2026-12-18,2026-12-18,CM,BSE,STK,500124,INE089A01031,DRREDDY,A,,,,,DR.REDDYS LABORATORIES LTD.,1393.0,1394.0,1372.0,1385.9,1385.9,1395.0,,1385.9,,,71142,1,1,F1,1,,,,
"""


def test_nse_bhavcopy_keeps_the_eq_close():
    frame = _read_nse_bhav(NSE_BHAV, date(2026, 12, 18))
    assert list(frame["symbol"]) == ["DRREDDY"]
    assert float(frame.iloc[0]["close"]) == 1385.7
    assert int(frame.iloc[0]["volume"]) == 2031559


def test_bse_bhavcopy_keeps_the_stock_close():
    frame = _read_bse_bhav(BSE_BHAV, date(2026, 12, 18))
    assert list(frame["symbol"]) == ["DRREDDY"]
    assert float(frame.iloc[0]["close"]) == 1385.9


def test_history_slice_returns_one_symbol():
    bars = pd.DataFrame(
        [
            {"date": date(2026, 12, 17), "symbol": "DRREDDY", "open": 1, "high": 1, "low": 1, "close": 10, "volume": 1},
            {"date": date(2026, 12, 18), "symbol": "TATASTEEL", "open": 1, "high": 1, "low": 1, "close": 11, "volume": 1},
            {"date": date(2026, 12, 18), "symbol": "DRREDDY", "open": 1, "high": 1, "low": 1, "close": 12, "volume": 1},
        ]
    )
    frame = _slice_history(bars, "DRREDDY", "DRREDDY.NS")
    assert list(frame["close"]) == [10, 12]


def test_isin_match_uses_the_nse_list(monkeypatch):
    listings = pd.DataFrame(
        [{"symbol": "DRREDDY", "name": "Dr. Reddy's Laboratories Limited", "isin": "INE089A01031", "series": "EQ"}]
    )
    monkeypatch.setattr("app.services.exchange.nse_listings", lambda: listings)
    monkeypatch.setattr(
        "app.services.exchange.bse_listings",
        lambda: pd.DataFrame(columns=["symbol", "name", "isin", "code"]),
    )
    match = resolve_isin("INE089A01031")
    assert match["symbol"] == "DRREDDY.NS"
    assert match["exchange"] == "NSE"


def test_nse_name_match_uses_the_nse_list(monkeypatch):
    listings = pd.DataFrame(
        [{"symbol": "TATASTEEL", "name": "Tata Steel Limited", "isin": "INE081A01020", "series": "EQ"}]
    )
    monkeypatch.setattr("app.services.exchange.nse_listings", lambda: listings)
    match = resolve_nse("Tata Steel")
    assert match["symbol"] == "TATASTEEL.NS"
