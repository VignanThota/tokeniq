import time
from config import PRODUCT_ID, SYMBOL, LEVERAGE
import client as C
import delta_client as DC
import stratergy as S
import risk_analysis as R

plan = S.EMACrossover(fast=9, slow=21)
risk     = None
latest_price = None

def on_ticker(data):
    global latest_price
    ticker = data.get("result", {})
    latest_price = float(ticker.get("close", 0))
    print(f"[TICKER] {SYMBOL} = {latest_price}")

def run_bot():
    global risk

    print("Starting Delta Exchange Trading Bot...")
    print(f"[INFO] Symbol:  {SYMBOL}")

    # 1. Set leverage
    C.set_leverage(PRODUCT_ID, LEVERAGE)
    print(f"[INFO] Leverage set to {LEVERAGE}x")

    # 2. Get wallet balance
    wallet = C.get_wallet()
    balance = float(wallet["meta"]["net_equity"])
    risk = R.RiskManagement(balance)
    print(f"[INFO] Available balance: {balance} USD")

    # 3. Preload candles for strategy warmup
    candles = C.get_candles(SYMBOL, resolution="4h", days=1)
    # print(candles)
    for candle in candles.get("result", []):
        # print(f"[CANDLE] {SYMBOL} = {candle['close']}")
        plan.update(float(candle["close"]))
    
    # print("[INFO] Strategy warmed up with historical candles")

    # 4. Start WebSocket for live prices
    ws = DC.DeltaWebSocket(on_ticker=on_ticker)
    ws.connect()
    print("[INFO] WebSocket connected\n")

    # 5. Main trading loop
    print("[BOT] Running... Press Ctrl+C to stop\n")
    while True:
        try:
            print(latest_price)
            if latest_price is None:
                time.sleep(1)
                continue

            signal = plan.update(latest_price)
            positions = C.get_positions()

            if signal and risk.is_safe_to_trade(positions):
                stop_loss, take_profit = risk.calculate_levels(latest_price, signal)
                size = risk.calculate_size(latest_price)

                print(f"\n SIGNAL: {signal.upper()} @ {latest_price}")
                print(f"   Size:        {size} contracts")
                print(f"   Stop Loss:   {stop_loss}")
                print(f"   Take Profit: {take_profit}")

                result = C.place_order(
                    product_id  = PRODUCT_ID,
                    side        = signal,
                    size        = size,
                    order_type  = "market_order",
                    stop_loss   = stop_loss,
                    take_profit = take_profit
                )

                if result.get("success"):
                    order_id = result["result"]["id"]
                    print(f"Order placed! ID: {order_id}")
                else:
                    print(f"Order failed: {result}")

            time.sleep(10)  # check every 10 seconds

        except KeyboardInterrupt:
            print("\n[BOT] Shutting down...")
            C.cancel_all_orders(PRODUCT_ID)
            print("[BOT] All orders cancelled. Bye!")
            break
        
        except Exception as e:
            print(f"[ERROR] {e}")
            time.sleep(5)

if __name__ == "__main__":
    run_bot()    
