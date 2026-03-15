"""
=========================================================
Fetches OHLC candles from Delta Exchange testnet and runs
an EMA crossover strategy backtest with full trade logging,
P&L tracking, and a rich HTML report.

Usage:
    pip install requests pandas numpy jinja2
    python backtest.py
"""

import requests
import json
import time
import math
from datetime import datetime
# from collections import deque

# ── Config ────────────────────────────────────────────────
BASE_URL   = "https://cdn-ind.testnet.deltaex.org"

SYMBOL        = "BTCUSD"
RESOLUTION    = "4h"        # candle size: 1m, 5m, 15m, 1h, 4h, 1d
EMA_FAST      = 9
EMA_SLOW      = 21
INITIAL_CAPITAL = 10_000    # USD
ORDER_SIZE_PCT  = 0.10      # 10% of capital per trade
LEVERAGE        = 10
STOP_LOSS_PCT   = 0.005     # 0.5%
TAKE_PROFIT_PCT = 0.010     # 1.0%
TAKER_FEE       = 0.0005    # 0.05%
DAYS_BACK = 365

# ── Helpers ───────────────────────────────────────────────

def get_candles(symbol, resolution, start_ts, end_ts):
    """Fetch OHLC candles from Delta Exchange REST API."""
    url    = f"{BASE_URL}/v2/history/candles"
    params = {
        "symbol":     symbol,
        "resolution": resolution,
        "start":      int(start_ts),
        "end":        int(end_ts),
    }
    headers = {"User-Agent": "python-backtester"}
    print(f"[FETCH] {symbol} {resolution} candles from {datetime.fromtimestamp(start_ts).date()} to {datetime.fromtimestamp(end_ts).date()} ...")
    try:
        r = requests.get(url, params=params, headers=headers, timeout=15)
        data = r.json()
        candles = data.get("result", [])
        if not candles:
            print(f"  [WARN] No candles returned. Response: {data}")
        else:
            print(f"  [OK] Got {len(candles)} candles")
        return candles
    except Exception as e:
        print(f"  [ERROR] {e}")
        return []


def calc_ema(prices, period):
    """Calculate EMA for a list of prices."""
    if len(prices) < period:
        return None
    k      = 2 / (period + 1)
    result = sum(prices[:period]) / period
    for p in prices[period:]:
        result = p * k + result * (1 - k)
    return result


def calc_rsi(prices, period=14):
    """Calculate RSI for context."""
    if len(prices) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(prices)):
        diff = prices[i] - prices[i-1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


# ── Backtester ────────────────────────────────────────────

class Backtester:
    def __init__(self, candles):
        self.candles  = candles
        self.capital  = INITIAL_CAPITAL
        self.trades   = []
        self.equity_curve = []

        # State
        self.position     = None   # dict: side, entry, size, stop, target, open_time
        self.last_signal  = None

    def run(self):
        print(f"\n[BACKTEST] Running EMA({EMA_FAST}/{EMA_SLOW}) on {len(self.candles)} candles...\n")
        closes = []

        for i, candle in enumerate(self.candles):
            ts    = candle.get("time") or candle.get("t") or candle.get("timestamp", 0)
            open_ = float(candle.get("open")  or candle.get("o", 0))
            high  = float(candle.get("high")  or candle.get("h", 0))
            low   = float(candle.get("low")   or candle.get("l", 0))
            close = float(candle.get("close") or candle.get("c", 0))

            if close == 0:
                continue

            closes.append(close)

            fast_ema = calc_ema(closes, EMA_FAST)
            slow_ema = calc_ema(closes, EMA_SLOW)

            if fast_ema is None or slow_ema is None:
                self.equity_curve.append({"ts": ts, "equity": self.capital, "price": close})
                continue

            # ── Check exits first ──
            if self.position:
                pnl = self._check_exit(high, low, close, ts)

            # ── Check entries ──
            signal = None
            if fast_ema > slow_ema and self.last_signal != "buy":
                signal = "buy"
            elif fast_ema < slow_ema and self.last_signal != "sell":
                signal = "sell"

            if signal and not self.position:
                self._open_position(signal, close, ts)
                self.last_signal = signal

            self.equity_curve.append({
                "ts":       ts,
                "equity":   self.capital + self._unrealized_pnl(close),
                "price":    close,
                "fast_ema": round(fast_ema, 2),
                "slow_ema": round(slow_ema, 2),
            })

        # Close any open position at last price
        if self.position and closes:
            self._force_close(closes[-1], self.candles[-1].get("time", 0))

        self._print_summary()
        return self._build_results()

    def _open_position(self, side, price, ts):
        size_usd   = self.capital * ORDER_SIZE_PCT * LEVERAGE
        contracts  = size_usd / price
        fee        = size_usd * TAKER_FEE

        stop   = price * (1 - STOP_LOSS_PCT)   if side == "buy" else price * (1 + STOP_LOSS_PCT)
        target = price * (1 + TAKE_PROFIT_PCT) if side == "buy" else price * (1 - TAKE_PROFIT_PCT)

        self.position = {
            "side":      side,
            "entry":     price,
            "contracts": contracts,
            "size_usd":  size_usd,
            "stop":      stop,
            "target":    target,
            "open_time": ts,
            "entry_fee": fee,
        }
        print(f"  [OPEN]  {side.upper():4s}  @ {price:>10.2f}  stop={stop:.2f}  target={target:.2f}")

    def _check_exit(self, high, low, close, ts):
        pos  = self.position
        side = pos["side"]
        hit  = None

        if side == "buy":
            if low  <= pos["stop"]:   hit = ("STOP LOSS",   pos["stop"])
            if high >= pos["target"]: hit = ("TAKE PROFIT", pos["target"])
        else:
            if high >= pos["stop"]:   hit = ("STOP LOSS",   pos["stop"])
            if low  <= pos["target"]: hit = ("TAKE PROFIT", pos["target"])

        if hit:
            reason, exit_price = hit
            self._close_position(exit_price, ts, reason)

    def _force_close(self, price, ts):
        self._close_position(price, ts, "END OF DATA")

    def _close_position(self, exit_price, ts, reason):
        pos       = self.position
        side      = pos["side"]
        contracts = pos["contracts"]

        raw_pnl = (exit_price - pos["entry"]) * contracts
        if side == "sell":
            raw_pnl = -raw_pnl

        exit_fee = pos["size_usd"] * TAKER_FEE
        net_pnl  = raw_pnl - pos["entry_fee"] - exit_fee
        ret_pct  = (net_pnl / (pos["size_usd"] / LEVERAGE)) * 100

        self.capital += net_pnl

        trade = {
            "side":       side,
            "entry":      pos["entry"],
            "exit":       exit_price,
            "open_time":  pos["open_time"],
            "close_time": ts,
            "pnl":        round(net_pnl, 4),
            "return_pct": round(ret_pct, 2),
            "reason":     reason,
            "win":        net_pnl > 0,
        }
        self.trades.append(trade)

        icon = "✅" if net_pnl > 0 else "❌"
        print(f"  [CLOSE] {side.upper():4s}  @ {exit_price:>10.2f}  PnL={net_pnl:>+9.2f} USD  ({reason}) {icon}")

        self.position = None

    def _unrealized_pnl(self, price):
        if not self.position:
            return 0
        pos  = self.position
        raw  = (price - pos["entry"]) * pos["contracts"]
        return raw if pos["side"] == "buy" else -raw

    def _print_summary(self):
        t = self.trades
        if not t:
            print("\n[RESULT] No trades executed.")
            return
        wins     = [x for x in t if x["win"]]
        losses   = [x for x in t if not x["win"]]
        total_pnl = sum(x["pnl"] for x in t)
        win_rate  = len(wins) / len(t) * 100

        print(f"\n{'='*55}")
        print(f"  BACKTEST RESULTS — EMA({EMA_FAST}/{EMA_SLOW}) on {SYMBOL}")
        print(f"{'='*55}")
        print(f"  Total Trades  : {len(t)}")
        print(f"  Win Rate      : {win_rate:.1f}%")
        print(f"  Total P&L     : ${total_pnl:+.2f}")
        print(f"  Final Capital : ${self.capital:.2f}")
        print(f"  Return        : {((self.capital / INITIAL_CAPITAL) - 1) * 100:+.2f}%")
        if wins:
            print(f"  Avg Win       : ${sum(x['pnl'] for x in wins)/len(wins):.2f}")
        if losses:
            print(f"  Avg Loss      : ${sum(x['pnl'] for x in losses)/len(losses):.2f}")
        print(f"{'='*55}\n")

    def _build_results(self):
        t         = self.trades
        wins      = [x for x in t if x["win"]]
        losses    = [x for x in t if not x["win"]]
        total_pnl = sum(x["pnl"] for x in t)

        # Max drawdown
        peak = INITIAL_CAPITAL
        max_dd = 0
        for pt in self.equity_curve:
            eq = pt["equity"]
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100
            if dd > max_dd:
                max_dd = dd

        # Sharpe (simplified daily)
        returns = []
        prev = INITIAL_CAPITAL
        for pt in self.equity_curve[::24]:   # sample daily
            r = (pt["equity"] - prev) / prev
            returns.append(r)
            prev = pt["equity"]
        avg_r  = sum(returns) / len(returns) if returns else 0
        std_r  = math.sqrt(sum((r - avg_r)**2 for r in returns) / len(returns)) if len(returns) > 1 else 1
        sharpe = (avg_r / std_r) * math.sqrt(252) if std_r > 0 else 0

        return {
            "symbol":          SYMBOL,
            "resolution":      RESOLUTION,
            "ema_fast":        EMA_FAST,
            "ema_slow":        EMA_SLOW,
            "total_trades":    len(t),
            "wins":            len(wins),
            "losses":          len(losses),
            "win_rate":        round(len(wins) / len(t) * 100, 1) if t else 0,
            "total_pnl":       round(total_pnl, 2),
            "final_capital":   round(self.capital, 2),
            "return_pct":      round((self.capital / INITIAL_CAPITAL - 1) * 100, 2),
            "max_drawdown":    round(max_dd, 2),
            "sharpe_ratio":    round(sharpe, 2),
            "avg_win":         round(sum(x["pnl"] for x in wins) / len(wins), 2) if wins else 0,
            "avg_loss":        round(sum(x["pnl"] for x in losses) / len(losses), 2) if losses else 0,
            "profit_factor":   round(
                sum(x["pnl"] for x in wins) / abs(sum(x["pnl"] for x in losses)), 2
            ) if losses and sum(x["pnl"] for x in losses) != 0 else 0,
            "trades":          t,
            "equity_curve":    self.equity_curve,
            "initial_capital": INITIAL_CAPITAL,
        }


# ── HTML Report Generator ─────────────────────────────────

def generate_html_report(results):
    trades_json = json.dumps(results["trades"])
    equity_json = json.dumps([
        {"x": pt["ts"] * 1000, "y": round(pt["equity"], 2)}
        for pt in results["equity_curve"]
    ])
    price_json = json.dumps([
        {"x": pt["ts"] * 1000, "y": round(pt["price"], 2)}
        for pt in results["equity_curve"]
    ])
    fast_ema_json = json.dumps([
        {"x": pt["ts"] * 1000, "y": pt.get("fast_ema")}
        for pt in results["equity_curve"] if pt.get("fast_ema")
    ])
    slow_ema_json = json.dumps([
        {"x": pt["ts"] * 1000, "y": pt.get("slow_ema")}
        for pt in results["equity_curve"] if pt.get("slow_ema")
    ])

    pnl_color  = "#1a7a4a" if results["total_pnl"] >= 0 else "#b91c1c"
    ret_color  = "#1a7a4a" if results["return_pct"] >= 0 else "#b91c1c"

    trade_rows = ""
    for tr in results["trades"]:
        open_dt  = datetime.fromtimestamp(tr["open_time"]).strftime("%m/%d %H:%M")
        close_dt = datetime.fromtimestamp(tr["close_time"]).strftime("%m/%d %H:%M")
        pnl_col  = "#15803d" if tr["win"] else "#b91c1c"
        badge    = f'<span class="badge {"win" if tr["win"] else "loss"}">{"WIN" if tr["win"] else "LOSS"}</span>'
        trade_rows += f"""
        <tr>
            <td>{badge}</td>
            <td class="side-{tr['side']}">{tr['side'].upper()}</td>
            <td>{open_dt}</td>
            <td>{close_dt}</td>
            <td>${tr['entry']:,.2f}</td>
            <td>${tr['exit']:,.2f}</td>
            <td style="color:{pnl_col};font-weight:500">${tr['pnl']:+,.2f}</td>
            <td style="color:{pnl_col}">{tr['return_pct']:+.2f}%</td>
            <td><span class="reason">{tr['reason']}</span></td>
        </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Backtest Report — {results['symbol']} EMA({results['ema_fast']}/{results['ema_slow']})</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chartjs-adapter-date-fns@3.0.0/dist/chartjs-adapter-date-fns.bundle.min.js"></script>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #0f1117; color: #e2e8f0; min-height: 100vh; }}
  .header {{ background: #1a1d2e; border-bottom: 1px solid #2d3148; padding: 24px 32px; display: flex; align-items: center; justify-content: space-between; }}
  .header h1 {{ font-size: 22px; font-weight: 600; color: #f8fafc; }}
  .header .sub {{ font-size: 13px; color: #94a3b8; margin-top: 4px; }}
  .badge-live {{ background: #14532d; color: #4ade80; font-size: 11px; padding: 4px 10px; border-radius: 20px; font-weight: 600; }}
  .container {{ max-width: 1200px; margin: 0 auto; padding: 24px 32px; }}
  .metrics {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 28px; }}
  .metric {{ background: #1a1d2e; border: 1px solid #2d3148; border-radius: 10px; padding: 16px; }}
  .metric .label {{ font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 6px; }}
  .metric .value {{ font-size: 24px; font-weight: 600; color: #f8fafc; }}
  .metric .value.pos {{ color: #4ade80; }}
  .metric .value.neg {{ color: #f87171; }}
  .metric .value.neutral {{ color: #94a3b8; }}
  .section {{ background: #1a1d2e; border: 1px solid #2d3148; border-radius: 12px; padding: 20px; margin-bottom: 20px; }}
  .section h2 {{ font-size: 14px; font-weight: 600; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 16px; }}
  .chart-wrap {{ position: relative; width: 100%; height: 280px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th {{ text-align: left; padding: 8px 12px; font-size: 11px; font-weight: 600; color: #64748b; text-transform: uppercase; letter-spacing: 0.06em; border-bottom: 1px solid #2d3148; }}
  td {{ padding: 10px 12px; border-bottom: 1px solid #1e2235; color: #cbd5e1; }}
  tr:hover td {{ background: #1e2235; }}
  .badge {{ font-size: 10px; font-weight: 700; padding: 3px 8px; border-radius: 4px; letter-spacing: 0.05em; }}
  .badge.win {{ background: #14532d; color: #4ade80; }}
  .badge.loss {{ background: #450a0a; color: #f87171; }}
  .side-buy {{ color: #4ade80; font-weight: 600; }}
  .side-sell {{ color: #f87171; font-weight: 600; }}
  .reason {{ font-size: 11px; color: #64748b; background: #0f1117; padding: 2px 8px; border-radius: 4px; }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
  @media (max-width: 700px) {{ .two-col {{ grid-template-columns: 1fr; }} .metrics {{ grid-template-columns: repeat(2, 1fr); }} }}
</style>
</head>
<body>

<div class="header">
  <div>
    <h1>EMA Crossover Backtest : {results['symbol']}</h1>
    <div class="sub">EMA({results['ema_fast']}/{results['ema_slow']}) : {results['resolution']} candles : Last {DAYS_BACK} days : Leverage {LEVERAGE}x</div>
  </div>
  <span class="badge-live">TESTNET</span>
</div>

<div class="container">

  <!-- Metrics -->
  <div class="metrics">
    <div class="metric">
      <div class="label">Total Return</div>
      <div class="value {'pos' if results['return_pct'] >= 0 else 'neg'}">{results['return_pct']:+.2f}%</div>
    </div>
    <div class="metric">
      <div class="label">Total P&L</div>
      <div class="value {'pos' if results['total_pnl'] >= 0 else 'neg'}">${results['total_pnl']:+,.2f}</div>
    </div>
    <div class="metric">
      <div class="label">Win Rate</div>
      <div class="value neutral">{results['win_rate']}%</div>
    </div>
    <div class="metric">
      <div class="label">Total Trades</div>
      <div class="value neutral">{results['total_trades']}</div>
    </div>
    <div class="metric">
      <div class="label">Max Drawdown</div>
      <div class="value neg">-{results['max_drawdown']}%</div>
    </div>
    <div class="metric">
      <div class="label">Sharpe Ratio</div>
      <div class="value {'pos' if results['sharpe_ratio'] >= 1 else 'neutral'}">{results['sharpe_ratio']}</div>
    </div>
    <div class="metric">
      <div class="label">Profit Factor</div>
      <div class="value {'pos' if results['profit_factor'] >= 1 else 'neg'}">{results['profit_factor']}</div>
    </div>
    <div class="metric">
      <div class="label">Final Capital</div>
      <div class="value neutral">${results['final_capital']:,.2f}</div>
    </div>
  </div>

  <!-- Equity Curve -->
  <div class="section">
    <h2>Equity Curve</h2>
    <div class="chart-wrap">
      <canvas id="equityChart"></canvas>
    </div>
  </div>

  <!-- Price + EMA -->
  <div class="section">
    <h2>Price & EMA Lines</h2>
    <div class="chart-wrap">
      <canvas id="priceChart"></canvas>
    </div>
  </div>

  <!-- Stats + Win/Loss -->
  <div class="two-col">
    <div class="section">
      <h2>Trade Stats</h2>
      <table>
        <tr><td>Winning Trades</td><td style="color:#4ade80;font-weight:500">{results['wins']}</td></tr>
        <tr><td>Losing Trades</td><td style="color:#f87171;font-weight:500">{results['losses']}</td></tr>
        <tr><td>Avg Win</td><td style="color:#4ade80">${results['avg_win']:+,.2f}</td></tr>
        <tr><td>Avg Loss</td><td style="color:#f87171">${results['avg_loss']:+,.2f}</td></tr>
        <tr><td>Stop Loss %</td><td>{STOP_LOSS_PCT*100:.1f}%</td></tr>
        <tr><td>Take Profit %</td><td>{TAKE_PROFIT_PCT*100:.1f}%</td></tr>
        <tr><td>Taker Fee</td><td>{TAKER_FEE*100:.2f}%</td></tr>
      </table>
    </div>
    <div class="section">
      <h2>Win / Loss Split</h2>
      <div class="chart-wrap" style="height:200px">
        <canvas id="pieChart"></canvas>
      </div>
    </div>
  </div>

  <!-- Trade Log -->
  <div class="section">
    <h2>Trade Log ({results['total_trades']} trades)</h2>
    <div style="overflow-x:auto">
      <table>
        <thead>
          <tr>
            <th></th><th>Side</th><th>Open</th><th>Close</th>
            <th>Entry</th><th>Exit</th><th>P&L</th><th>Return</th><th>Reason</th>
          </tr>
        </thead>
        <tbody>
          {trade_rows if trade_rows else '<tr><td colspan="9" style="text-align:center;color:#64748b;padding:32px">No trades executed</td></tr>'}
        </tbody>
      </table>
    </div>
  </div>

</div>

<script>
const equityData = {equity_json};
const priceData  = {price_json};
const fastEMA    = {fast_ema_json};
const slowEMA    = {slow_ema_json};

const gridColor  = 'rgba(45,49,72,0.8)';
const textColor  = '#64748b';

// Equity chart
new Chart(document.getElementById('equityChart'), {{
  type: 'line',
  data: {{
    datasets: [{{
      label: 'Portfolio Equity',
      data: equityData,
      borderColor: '#6366f1',
      backgroundColor: 'rgba(99,102,241,0.08)',
      fill: true,
      borderWidth: 2,
      pointRadius: 0,
      tension: 0.3,
    }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    parsing: false,
    scales: {{
      x: {{ type: 'time', time: {{ unit: 'day' }}, ticks: {{ color: textColor }}, grid: {{ color: gridColor }} }},
      y: {{ ticks: {{ color: textColor, callback: v => '$' + v.toLocaleString() }}, grid: {{ color: gridColor }} }}
    }},
    plugins: {{ legend: {{ display: false }} }}
  }}
}});

// Price + EMA chart
new Chart(document.getElementById('priceChart'), {{
  type: 'line',
  data: {{
    datasets: [
      {{ label: 'Price', data: priceData, borderColor: '#94a3b8', borderWidth: 1.5, pointRadius: 0, tension: 0.1 }},
      {{ label: `EMA {results['ema_fast']}`, data: fastEMA, borderColor: '#f59e0b', borderWidth: 1.5, pointRadius: 0, tension: 0.3 }},
      {{ label: `EMA {results['ema_slow']}`, data: slowEMA, borderColor: '#6366f1', borderWidth: 1.5, pointRadius: 0, tension: 0.3 }},
    ]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    parsing: false,
    scales: {{
      x: {{ type: 'time', time: {{ unit: 'day' }}, ticks: {{ color: textColor }}, grid: {{ color: gridColor }} }},
      y: {{ ticks: {{ color: textColor, callback: v => '$' + v.toLocaleString() }}, grid: {{ color: gridColor }} }}
    }},
    plugins: {{
      legend: {{
        display: true,
        labels: {{ color: textColor, boxWidth: 12, font: {{ size: 12 }} }}
      }}
    }}
  }}
}});

// Pie chart
new Chart(document.getElementById('pieChart'), {{
  type: 'doughnut',
  data: {{
    labels: ['Wins', 'Losses'],
    datasets: [{{ data: [{results['wins']}, {results['losses']}], backgroundColor: ['#16a34a','#dc2626'], borderWidth: 0 }}]
  }},
  options: {{
    responsive: true, maintainAspectRatio: false,
    plugins: {{
      legend: {{ display: true, position: 'bottom', labels: {{ color: textColor, boxWidth: 12, font: {{ size: 12 }} }} }}
    }}
  }}
}});
</script>
</body>
</html>"""
    return html


# ── Main ──────────────────────────────────────────────────

def main():
    now        = int(time.time())
    start      = now - (DAYS_BACK * 24 * 3600)

    # Fetch candles
    candles = get_candles(SYMBOL, RESOLUTION, start, now)

    if not candles:
        print("\n[ERROR] Could not fetch candles. Trying production endpoint...")
        global BASE_URL
        BASE_URL = "https://api.india.delta.exchange"
        candles  = get_candles(SYMBOL, RESOLUTION, start, now)

    if not candles:
        print("[ERROR] Still no data. Please check symbol and endpoints.")
        return

    # Sort by time ascending
    candles.sort(key=lambda c: c.get("time") or c.get("t") or c.get("timestamp", 0))

    # Run backtest
    bt      = Backtester(candles)
    results = bt.run()

    # Save JSON results
    with open("backtest_results.json", "w") as f:
        json.dump({k: v for k, v in results.items() if k != "equity_curve"}, f, indent=2)
    print("[SAVED] backtest_results.json")

    # Generate HTML report
    html = generate_html_report(results)
    with open("backtest_report.html", "w") as f:
        f.write(html)
    print("[SAVED] backtest_report.html")
    print("\n→ Open backtest_report.html in your browser for the full visual report!\n")


if __name__ == "__main__":
    main()
