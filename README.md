# Fieldnote

Local research desk for prices, fundamentals, trend, and the notes you write yourself. It is a research record, not a recommendation to buy or sell. There is no login. Everything is stored in PostgreSQL.

## Run

```powershell
docker compose up -d
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Health check: http://127.0.0.1:8000/health

The default database is `postgresql+psycopg://stocks:stocks@localhost:5432/stocks`. Copy `.env.example` to `.env` to use another URL. Tables are created on the first successful connection. `docker compose stop` shuts the database down and keeps the data volume.

## Desk

Track a symbol such as `AAPL` or `RELIANCE.NS`. The home page lists each name with the last price, day change, trend, quality score, trend score, and the 90-session base case. Sort from the order control or the column headings.

When a holdings set has been scanned, quantity times the latest price is the market value. If the same listing appears more than once in the current sets, the quantities are added and the home page shows one line. The quantity stays on the home page after a later rate refresh. Totals are kept separate by currency, so rupee holdings are not added to a dollar quote. The total is compared with the sheet value for the names that resolved.

The home page draws charts for industry share, 20-session growth by industry, revenue growth by industry, and the 20-session growth of the largest holdings.

The check on an uploaded sheet refreshes each matched name as it is saved. **Refresh market** later walks every tracked name in the background and saves a new price history, a fundamental snapshot, and the latest headlines. Quantities from the uploaded sheets stay on the home page. The page updates while that pass is running. Headlines are listed on the desk and again on each instrument.

## Instrument

Opening a name shows the latest price, the trend and pattern, a two-year chart with the 50-day and 200-day averages, the technical checklist, the fundamental checklist, and scenarios at 30, 90, and 180 sessions.

**Refresh prices** replaces the daily bars and writes a new Yahoo fundamental snapshot, technical snapshot, projection set, and news list. For an NSE or BSE symbol it also reads the public company page.

That company read uses the consolidated Screener page when one exists, then the standalone page. It keeps quoted ratios, pros and cons, and the recent quarterly, profit-and-loss, balance-sheet, cash-flow, ratio, and shareholding tables. A read from the same day is reused. **Read company page** forces a fresh copy. Figures the page does not include are kept from the previous snapshot.

The balance sheet on that page is read across the last four published columns. The reading compares reserves, borrowings, and total assets from the earliest column to the latest, then states latest borrowings against equity capital plus reserves and fixed assets as a share of total assets. Those columns are year-ends plus a later interim when one exists. They are not four consecutive quarters.

## What a price refresh stores

- Daily bars for about two years. NSE and BSE symbols use the exchange closing prices. Other symbols still use Yahoo. Bars are replaced on the next refresh. Snapshots, projections, uploads, and notes are kept.
- A fundamental snapshot from Yahoo when the feed returns figures. Quality is scored only on the figures that are present.
- A technical snapshot: moving averages, RSI, MACD, Bollinger band, ATR, 20-session high and low, a named pattern, and a trend score. The trend score measures how strongly the recent structure agrees. It is not a buy rating.
- Three scenarios, at 30, 90, and 180 sessions, sharing one timestamp.

The scenario is a one-standard-deviation lognormal band. Drift is 40% recent log-return trend and 60% revenue growth, or a 5% prior when growth is missing, plus or minus 2 percentage points when the pattern is a trend, cross, or break. Longer horizons lean slightly toward trailing EPS times a P/E held between 8 and 32. Input coverage is how complete the inputs were, not a probability of profit.

## Uploads

Use Excel files, `.xls` or `.xlsx`, up to 15 MB each. One upload is a set: choose NSE name or ISIN, then add one or more files of that type. Both templates are on the upload page.

- `NSE name` and `QTY`. The name can be an NSE symbol or a company name.
- `ISIN no` and `QTY`.

The set is stored as it is. The check then matches each row against the exchange lists, not Yahoo. An NSE symbol or company name is matched on the NSE equity list. An ISIN is matched on that NSE list, and on the BSE scrip list only when NSE has no row for it. Daily prices for `.NS` and `.BO` symbols come from the exchange bhavcopy files. A match saves the symbol, the latest market price, quantity times that price, and the quality and trend. The same listing in the set is added into one quantity.

A row that does not match is listed in the error section. Edit the NSE name or the ISIN there and retry that row.

**Purge** moves the current uploaded records to the history table. Those quantities leave the home page. The stored file and the match result stay in history. Tracked names and their prices stay on the desk.

## Research

The default review interval is 30 days (7 to 365). The research queue lists names with no note, an overdue note, or a note due within 7 days.

A note stores the price you confirm, growth versus the previous note, growth since the first note, the detected pattern, the pattern you record (prefilled from the latest rule), thesis, risks, conviction from 1 to 5, an action, and the next review date. The first note has no growth figure. The app does not file a note on its own.

## Tests

```powershell
pytest
```
