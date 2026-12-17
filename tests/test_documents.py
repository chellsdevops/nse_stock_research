from pathlib import Path

import pandas as pd

from app.services.documents import facts_from_text, frame_to_facts, parse_spreadsheet, suggest_fundamentals


def test_text_extracts_labeled_figures_without_treating_growth_as_revenue():
    facts, symbols = facts_from_text(
        "Ticker: MSFT\nRevenue: $12.4B\nRevenue growth: 12%\nEPS: 11.80\nP/E: 35.2\nROE: 34%"
    )
    assert symbols == ["MSFT"]
    by_metric = {fact["metric"]: fact for fact in facts}
    assert by_metric["revenue"]["value"] == 12_400_000_000
    assert by_metric["revenue_growth"]["unit"] == "percent"
    assert by_metric["revenue_growth"]["value"] == 12
    assert by_metric["pe"]["value"] == 35.2
    assert by_metric["roe"]["value"] == 34
    suggested = suggest_fundamentals({"facts": facts})
    assert suggested["roe"] == 0.34
    assert suggested["revenue_growth"] == 0.12
    assert suggested["revenue"] == 12_400_000_000


def test_workbook_headers_map_onto_canonical_metrics(tmp_path: Path):
    frame = pd.DataFrame(
        [
            {
                "Ticker": "DEMO",
                "Period": "2024",
                "Revenue": 1_000_000,
                "EPS": 2.5,
                "P/E": 18,
                "ROE": 0.21,
            }
        ]
    )
    path = tmp_path / "facts.xlsx"
    frame.to_excel(path, index=False)
    parsed = parse_spreadsheet(path)
    assert parsed["symbols"] == ["DEMO"]
    metrics = {fact["metric"]: fact["value"] for fact in parsed["facts"]}
    assert metrics["revenue"] == 1_000_000
    assert metrics["eps"] == 2.5
    assert metrics["pe"] == 18
    assert metrics["roe"] == 0.21


def test_frame_ignores_blank_and_total_rows():
    frame = pd.DataFrame([{"symbol": "Total", "revenue": 10}, {"symbol": "", "eps": None}])
    facts, symbols = frame_to_facts(frame, origin="sheet:test")
    assert symbols == []
    assert facts == []
