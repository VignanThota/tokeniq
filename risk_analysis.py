from config import STOP_LOSS_PCT, TAKE_PROFIT_PCT

class RiskManagement:
    def __init__(self,balance_usd):
        self.balance      = balance_usd
        self.max_risk_pct = 0.02   # risk max 2% of balance per trade

    def calculate_levels(self, entry_price: float, side: str):
        if side == "buy":
            stop_loss   = entry_price * (1 - STOP_LOSS_PCT)
            take_profit = entry_price * (1 + TAKE_PROFIT_PCT)
        else:
            stop_loss   = entry_price * (1 + STOP_LOSS_PCT)
            take_profit = entry_price * (1 - TAKE_PROFIT_PCT)
        return round(stop_loss, 1), round(take_profit, 1)

    def calculate_size(self, entry_price: float):
        risk_amount   = self.balance * self.max_risk_pct
        risk_per_unit = entry_price * STOP_LOSS_PCT
        size = int(risk_amount / risk_per_unit)
        return max(1, size)  # at least 1 contract

    def is_safe_to_trade(self, open_positions):
        # Don't open more than 1 position at a time
        return len(open_positions.get("result", [])) == 0