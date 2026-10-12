import json
import sys
from datetime import date

sys.path.insert(0, ".")
from niftylens.adapters.yahoo import YahooFinanceAdapter

symbols = ["TCS", "INFY", "RELIANCE", "HDFCBANK"]
adapter = YahooFinanceAdapter()
results = {}

for sym in symbols:
    res = adapter.fetch_daily_bars(sym, date(2024, 1, 15), date(2024, 1, 19))
    cas = res.metadata.get("corporate_actions", [])
    df = res.data
    jan18 = df[df["trade_date"] == date(2024, 1, 18)].iloc[0] if not df.empty else None
    results[sym] = {
        "bars_count": len(df),
        "jan18_raw_open": float(jan18["open"]) if jan18 is not None else None,
        "jan18_raw_close": float(jan18["close"]) if jan18 is not None else None,
        "jan18_volume": int(jan18["volume"]) if jan18 is not None else None,
        "corporate_actions": [
            f"{ca.action_type}:{ca.ex_date}:{ca.dividend_amount or ca.ratio_numerator}"
            for ca in cas
        ],
    }

print(json.dumps(results, indent=2, default=str))
