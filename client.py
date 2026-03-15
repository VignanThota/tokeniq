import requests, json, time
from config import BASE_URL, API_KEY, API_SECRET
from authentication import get_headers


def _parse_response(response):
    if not response.text or not response.text.strip():
        return {
            "success": response.ok,
            "status_code": response.status_code,
            "result": None
        }

    try:
        return response.json()
    except requests.exceptions.JSONDecodeError:
        return {
            "success": False,
            "status_code": response.status_code,
            "error": {
                "code": "NON_JSON_RESPONSE",
                "message": response.text[:500]
            }
        }

def _get(path, params=None):
    query_string = ""

    if params:
        query_string = "?" + "&".join(f"{k}={v}" for k, v in params.items())
    headers = get_headers(API_KEY, API_SECRET, "GET", path, query_string)

    response = requests.get(BASE_URL + path, params=params, headers=headers, timeout=(3, 10))
    return _parse_response(response)

def _post(path, payload=None):
    payload = json.dumps(payload, separators=(",", ":"), sort_keys=True) if payload else ""
    headers = get_headers(API_KEY, API_SECRET, "POST", path, "", payload)
    headers["Content-Type"] = "application/json"
    response = requests.post(BASE_URL + path, data=payload, headers=headers, timeout=(3, 10))
    return _parse_response(response)

def _delete(path, payload):
    payload = json.dumps(payload, separators=(",", ":"), sort_keys=True) if payload else ""
    headers = get_headers(API_KEY, API_SECRET, "DELETE", path, "", payload)
    headers["Content-Type"] = "application/json"
    response = requests.delete(BASE_URL + path, data=payload, headers=headers, timeout=(3, 10))
    return _parse_response(response)

def get_ticker(symbol):
    path = f"/v2/tickers/{symbol}"
    return _get(path)

def get_candles(symbol, resolution="4h", days=30):
    end = int(time.time()) 
    start = end - (days * 24 * 60 * 60)
    return _get("/v2/history/candles", {
        "symbol": symbol,
        "resolution": resolution,
        'start'      : str(start),
        'end'        : str(end)
    })


#Account
def get_wallet():
    return _get("/v2/wallet/balances")

def get_positions():
    return _get("/v2/positions/margined")

def get_open_orders(product_id):
    return _get("/v2/orders", {"product_ids": product_id, "states": "open"})




#Orders
def place_order(product_id, side, size, order_type="market_order",
                limit_price=None, stop_loss=None, take_profit=None):
    body = {
        "product_id": product_id,
        "size":       size,
        "side":       side,           # "buy" or "sell"
        "order_type": order_type,     # "market_order" or "limit_order"
        "time_in_force": "gtc"
    }
    if limit_price:
        body["limit_price"] = str(limit_price)
    if stop_loss:
        body["bracket_stop_loss_price"] = str(stop_loss)
        body["bracket_stop_trigger_method"] = "last_traded_price"
    if take_profit:
        body["bracket_take_profit_price"] = str(take_profit)
    return _post("/v2/orders", body)

def cancel_order(order_id, product_id):
    return _delete("/v2/orders", {"id": order_id, "product_id": product_id})

def cancel_all_orders(product_id):
    return _delete("/v2/orders/all", {"product_id": product_id})

def set_leverage(product_id, leverage):
    return _post(f"/v2/products/{product_id}/orders/leverage",
                 {"leverage": leverage})

