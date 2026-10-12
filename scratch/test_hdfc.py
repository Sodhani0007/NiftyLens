import json
import urllib.request

url = "https://query1.finance.yahoo.com/v8/finance/chart/HDFCBANK.NS?period1=1704067200&period2=1730000000&interval=1d&events=div,split"
req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
try:
    with urllib.request.urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        res = data["chart"]["result"][0]
        print("Events:", res.get("events"))
        indicators = res["indicators"]["quote"][0]
        timestamps = res["timestamp"]
        print(
            "First 3 quotes:",
            [
                (timestamps[i], indicators["open"][i], indicators["close"][i])
                for i in range(min(3, len(timestamps)))
            ],
        )
except Exception as e:
    print("Error:", e)
