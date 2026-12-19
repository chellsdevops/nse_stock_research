import pandas as pd

from app.desk import book_from_scans
from app.services.holdings import holdings_from_frame
from app.services.resolve import choose_quote, name_score


def test_holdings_sheet_keeps_the_nse_name_and_quantity():
    frame = pd.DataFrame(
        [
            {"NSE name": "RELIANCE", "QTY": 80},
            {"NSE name": "Total", "QTY": 80},
        ]
    )
    rows = holdings_from_frame(frame)
    assert len(rows) == 1
    assert rows[0]["name"] == "RELIANCE"
    assert rows[0]["quantity"] == 80


def test_isin_sheet_keeps_the_isin_and_quantity():
    frame = pd.DataFrame(
        [
            {"ISIN no": "INE002A01018", "QTY": 80},
            {"ISIN no": "Total", "QTY": 80},
        ]
    )
    rows = holdings_from_frame(frame, kind="isin")
    assert len(rows) == 1
    assert rows[0]["isin"] == "INE002A01018"
    assert rows[0]["quantity"] == 80
    assert rows[0]["kind"] == "isin"


def test_fundamentals_template_is_not_treated_as_a_holding():
    frame = pd.DataFrame([{"symbol": "DEMO", "period": "2024", "revenue": 10, "pe": 18}])
    assert holdings_from_frame(frame) == []


def test_listing_choice_prefers_the_nse_name():
    assert name_score("Bharat Electronics Limited", "Bharat Electronics Limited") > 0.9
    chosen = choose_quote(
        "Bharat Electronics Limited",
        [
            {"symbol": "BEL", "quoteType": "EQUITY", "longname": "Bel Fuse Inc.", "exchDisp": "NYSE"},
            {"symbol": "BEL.NS", "quoteType": "EQUITY", "longname": "Bharat Electronics Limited", "exchDisp": "NSE"},
            {"symbol": "BEL.BO", "quoteType": "EQUITY", "longname": "Bharat Electronics Limited", "exchDisp": "Bombay"},
        ],
    )
    assert chosen["symbol"] == "BEL.NS"


def test_abbreviation_prefers_the_nse_symbol_over_a_lookalike():
    chosen = choose_quote(
        "GSFC Limited",
        [
            {"symbol": "JE00BS6BLD26-USD.LU", "quoteType": "EQUITY", "longname": "GSFCI      280105", "exchDisp": "LUX"},
            {
                "symbol": "GSFC.NS",
                "quoteType": "EQUITY",
                "longname": "Gujarat State Fertilizers & Chemicals Limited",
                "exchDisp": "NSE",
            },
        ],
        prefer_india=True,
    )
    assert chosen["symbol"] == "GSFC.NS"
    assert name_score("GSFC Limited", "GSFCI      280105") < 0.52


def test_same_instrument_quantities_add_across_files_in_a_set():
    book = book_from_scans(
        [
            [{"symbol": "DRREDDY.NS", "quantity": 20}],
            [{"symbol": "DRREDDY.NS", "quantity": 70}, {"symbol": "INFY.NS", "quantity": 30}],
        ]
    )
    assert book["DRREDDY.NS"]["quantity"] == 90
    assert book["INFY.NS"]["quantity"] == 30
    assert "DRREDDY.BO" not in book


def test_allocation_groups_share_performance_and_industry():
    from app.desk import allocation_from_rows

    allocation = allocation_from_rows(
        [
            {
                "symbol": "INFY.NS",
                "name": "Infosys",
                "currency": "INR",
                "value_n": 300,
                "value": "INR 300.00",
                "trend": "Up",
                "industry": "Information Technology Services",
                "growth_n": 0.10,
                "revenue_growth_n": 0.08,
            },
            {
                "symbol": "TCS.NS",
                "name": "TCS",
                "currency": "INR",
                "value_n": 100,
                "value": "INR 100.00",
                "trend": "Down",
                "industry": "Information Technology Services",
                "growth_n": -0.02,
                "revenue_growth_n": 0.04,
            },
        ]
    )
    assert allocation["shares"][0]["symbol"] == "INFY.NS"
    assert allocation["shares"][0]["share"] == "75.0%"
    assert allocation["performance"][0]["label"] == "Up"
    assert allocation["industry"][0]["share"] == "100.0%"
    assert "<svg" in allocation["charts"]["industry_donut"]
    assert "20-session growth by industry" in allocation["charts"]["industry_growth"]
    assert "INFY" in allocation["charts"]["holding_growth"]


def test_weak_names_are_not_forced_onto_a_listing():
    chosen = choose_quote(
        "Classic Diamonds (I) Limited",
        [{"symbol": "DIAMONDS.NS", "quoteType": "EQUITY", "longname": "Something Unrelated Limited"}],
    )
    assert chosen is None
