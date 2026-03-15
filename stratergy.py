from collections import deque

def ema(prices, period):
    if len(prices) < period:
        return None
    k = 2 / (period + 1)
    result = sum(list(prices)[:period]) / period
    for price in list(prices)[period:]:
        result = price * k + result * (1 - k)
    return result

class EMACrossover:
    def __init__(self, fast=9, slow=21):
        self.fast   = fast
        self.slow   = slow
        self.prices = deque(maxlen=slow + 10)
        self.last_signal = None

    def update(self, close_price: float):
        self.prices.append(close_price)
        return self.get_signal()

    def get_signal(self):
        fast_ema = ema(self.prices, self.fast)
        slow_ema = ema(self.prices, self.slow)

        if fast_ema is None or slow_ema is None:
            return None  # not enough data yet

        if fast_ema > slow_ema and self.last_signal != "buy":
            self.last_signal = "buy"
            return "buy"
        elif fast_ema < slow_ema and self.last_signal != "sell":
            self.last_signal = "sell"
            return "sell"
        return None  # no new signal
