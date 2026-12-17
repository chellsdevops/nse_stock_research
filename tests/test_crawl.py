from app.services.crawl import parse_screener_html

SAMPLE = """
<html><body>
<ul id="top-ratios">
  <li><span class="name">Market Cap</span><span class="value">₹ <span class="number">1,00,000</span> Cr.</span></li>
  <li><span class="name">Current Price</span><span class="value">₹ <span class="number">500</span></span></li>
  <li><span class="name">Stock P/E</span><span class="value"><span class="number">20.5</span></span></li>
  <li><span class="name">Book Value</span><span class="value">₹ <span class="number">250</span></span></li>
  <li><span class="name">Dividend Yield</span><span class="value"><span class="number">1.2</span> %</span></li>
  <li><span class="name">ROE</span><span class="value"><span class="number">15</span> %</span></li>
</ul>
<section id="analysis">
  <div class="pros"><ul><li>Sales have grown.</li></ul></div>
  <div class="cons"><ul><li>Debt is rising.</li></ul></div>
</section>
<section id="profit-loss">
  <p>Figures in Rs. Crores</p>
  <table>
    <tr><th></th><th>Mar 2024</th><th>Mar 2025</th><th>TTM</th></tr>
    <tr><td>Sales</td><td>800</td><td>1,000</td><td>1,100</td></tr>
    <tr><td>Sales growth</td><td></td><td>+25%</td><td>+10%</td></tr>
    <tr><td>OPM %</td><td>18%</td><td>20%</td><td>19%</td></tr>
    <tr><td>EPS in Rs</td><td>10</td><td>12.5</td><td>13</td></tr>
  </table>
</section>
</body></html>
"""


def test_screener_page_maps_ratios_and_keeps_the_statement():
    parsed = parse_screener_html(SAMPLE, "https://www.screener.in/company/DEMO/consolidated/")
    assert parsed["values"]["pe"] == 20.5
    assert parsed["values"]["roe"] == 0.15
    assert parsed["values"]["dividend_yield"] == 0.012
    assert parsed["values"]["market_cap"] == 1_000_000_000_000
    assert parsed["values"]["pb"] == 2
    assert parsed["values"]["revenue"] == 10_000_000_000
    assert parsed["values"]["revenue_growth"] == 0.25
    assert parsed["values"]["operating_margin"] == 0.20
    assert parsed["values"]["eps"] == 12.5
    assert parsed["insights"]["pros"] == ["Sales have grown."]
    assert parsed["sections"][0]["headers"] == ["Mar 2024", "Mar 2025", "TTM"]
    assert parsed["score"] is not None
