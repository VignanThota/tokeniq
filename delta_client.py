# ws_client.py
import time
import json
import threading
import websocket
from config import WS_URL, API_KEY, API_SECRET, SYMBOL
from authentication import generate_signature

class DeltaWebSocket:
    def __init__(self, on_ticker=None, on_orderbook=None, on_trade=None):
        self.on_ticker    = on_ticker
        self.on_orderbook = on_orderbook
        self.on_trade     = on_trade
        self.ws           = None

    def _on_open(self, ws):
        print("[WS] Connected")
        # Subscribe to public channels
        ws.send(json.dumps({
            "type": "subscribe",
            "payload": {
                "channels": [
                    {"name": "v2/ticker",    "symbols": [SYMBOL]},
                    {"name": "l2_orderbook", "symbols": [SYMBOL]},
                    {"name": "all_trades",   "symbols": [SYMBOL]},
                    {"name": "mark_price",   "symbols": [SYMBOL]},
                ]
            }
        }))
        # Authenticate for private channels (orders, positions)
        timestamp = str(int(time.time()))
        signature = generate_signature(API_SECRET, f"GET{timestamp}/live")
        ws.send(json.dumps({
            "type": "key-auth",
            "payload": {
                "api-key":   API_KEY,
                "timestamp": timestamp,
                "signature": signature
            }
        }))

    def _on_auth(self, ws):
        # Subscribe to private channels after auth
        ws.send(json.dumps({
            "type": "subscribe",
            "payload": {
                "channels": [
                    {"name": "positions", "symbols": [SYMBOL]},
                    {"name": "orders", "symbols": [SYMBOL]},
                    {"name": "v2/user_trades", "symbols": [SYMBOL]}
                ]
            }
        }))

    def _on_message(self, ws, message):
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            print(f"[WS] Non-JSON message: {message}")
            return

        mtype = (data.get("type") or "").lower()
        channel = (data.get("channel") or data.get("name") or "").lower()
        payload = data.get("result")
        if payload is None:
            payload = data.get("data")

        is_direct_ticker = isinstance(data, dict) and (
            "close" in data and "symbol" in data
        )
        is_ticker_payload = isinstance(payload, dict) and (
            "close" in payload or "mark_price" in payload
        )

        if (mtype == "key-auth" and data.get("success") and data.get("status") == "authenticated") or mtype == "authenticated":
            self._on_auth(ws)
        elif self.on_ticker and (
            mtype in {"v2/ticker", "ticker"}
            or channel in {"v2/ticker", "ticker"}
            or is_ticker_payload
            or is_direct_ticker
        ):
            normalized = data
            if is_direct_ticker:
                normalized = {"type": "v2/ticker", "result": data}
            elif isinstance(payload, dict) and "result" not in data:
                normalized = {"type": "v2/ticker", "result": payload}
            self.on_ticker(normalized)
        elif mtype == "subscriptions":
            print(f"[WS] Subscribed: {data.get('channels', [])}")
        elif mtype == "l2_orderbook" and self.on_orderbook:
            self.on_orderbook(data)
        elif mtype == "all_trades" and self.on_trade:
            self.on_trade(data)
        elif mtype == "orders":
            print(f"[ORDER UPDATE] {data}")
        elif mtype == "positions":
            print(f"[POSITION UPDATE] {data}")

    def _on_error(self, _ws, error):
        print(f"[WS ERROR] {error}")

    def _on_close(self, _ws, _close_status_code, _close_msg):
        print("[WS] Disconnected — reconnecting in 5s...")
        time.sleep(5)
        self.connect()

    def connect(self):
        self.ws = websocket.WebSocketApp(
            WS_URL,
            on_open    = self._on_open,
            on_message = self._on_message,
            on_error   = self._on_error,
            on_close   = self._on_close
        )
        t = threading.Thread(target=self.ws.run_forever, daemon=True)
        t.start()
