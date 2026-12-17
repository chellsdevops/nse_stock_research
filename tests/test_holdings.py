import pandas as pd

from app.services.holdings import holdings_from_frame
from app.services.resolve import choose_quote, name_score


def test_holdings_sheet_keeps_every_company_and_its_rupee_price():
    frame = pd.DataFrame(
        [
            {
                "ISIN": "INE263A01024",
                "ISIN Description": "Bharat Electronics Limited",
                "Quantity": 600,
                "Market Rate": 412.8,
                "Value in Rupees": 247680,
            },
            {
                "ISIN": "",
                "ISIN Description": "Total",
                "Quantity": 600,
                "Market Rate": 1,
                "Value in Rupees": 1,
            },
        ]
    )
    rows = holdings_from_frame(frame)
    assert len(rows) == 1
    assert rows[0]["name"] == "Bharat Electronics Limited"
    assert rows[0]["isin"] == "INE263A01024"
    assert rows[0]["quantity"] == 600
    assert rows[0]["file_price"] == 412.8
    assert rows[0]["file_value"] == 247680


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


def test_weak_names_are_not_forced_onto_a_listing():
    chosen = choose_quote(
        "Classic Diamonds (I) Limited",
        [{"symbol": "DIAMONDS.NS", "quoteType": "EQUITY", "longname": "Something Unrelated Limited"}],
    )
    assert chosen is None
