Every 4-hours candle arrives
        │
        ▼
Calculate EMA(9) and EMA(21) on all closes so far
        │
        ├─── If position is OPEN ──────────────────────────────┐
        │         │                                            │
        │    Check BUY position          Check SELL position   │
        │    high >= TP? → Close WIN     low  <= TP? → WIN     │
        │    low  <= SL? → Close LOSS    high >= SL? → LOSS    │
        │                                                      │
        └─── If NO position ───────────────────────────────────┘
                  │
         EMA9 > EMA21 and last≠buy  →  OPEN BUY
         EMA9 < EMA21 and last≠sell →  OPEN SELL
         else → wait for next candle

----------------------------------------------------------------------------


Parameter	       Value	            Meaning
EMA Fast	       9	                9-period EMA of close prices
EMA Slow	       21	                21-period EMA of close prices
Stop Loss	       0.50%	            Exit loss if price moves 0.5% against you
Take Profit	       1.00%	            Exit profit if price moves 1.0% in your favour
Risk:Reward	       1 : 2	            For every $1 risked, target $2 gain
Leverage	       10x	                Position size amplified 10x
Order Size	       10% of capital	    Each trade uses 10% of available balance