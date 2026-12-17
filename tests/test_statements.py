from app.services.statements import read_balance_sheet


def test_balance_sheet_reads_the_last_four_published_columns():
    reading = read_balance_sheet(
        {
            "title": "Balance sheet",
            "headers": ["Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"],
            "rows": [
                {"label": "Equity Capital", "values": ["235", "235", "235", "235"]},
                {"label": "Reserves", "values": ["50,983", "49,167", "48,504", "48,595"]},
                {"label": "Borrowings", "values": ["1,484", "1,648", "1,478", "1,672"]},
                {"label": "Fixed Assets", "values": ["53,744", "54,335", "57,428", "57,618"]},
                {"label": "Total Assets", "values": ["78,489", "79,863", "79,738", "82,907"]},
            ],
        }
    )
    assert reading["headers"] == ["Mar 2024", "Mar 2025", "Mar 2026", "Sep 2026"]
    reserves = next(line for line in reading["lines"] if line["label"] == "Reserves")
    assert reserves["change"] == "-5%"
    assert "Borrowings rose" in reading["summary"]
    assert "Reserves fell" in reading["summary"]
    assert "0.03 times" in reading["summary"]
    assert "not four consecutive quarters" in reading["note"]
