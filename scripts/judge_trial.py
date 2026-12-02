import datetime
import json
import urllib.error
import urllib.parse
import urllib.request

TICKERS = ["7203.T", "6920.T", "5344.T", "NVDA",
           "SPY", "BRK-B", "^N225", "JPY=X"]

for t in TICKERS:
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(t) + "?range=1mo&interval=1d")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        body = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        print(f"{t}: 取得不可 (HTTP {e.code})")
        continue
    except Exception as e:
        print(f"{t}: 取得不可 ({e})")
        continue
    try:
        res = json.loads(body)["chart"]["result"][0]
        ts = res["timestamp"]
        closes = res["indicators"]["quote"][0]["close"]
    except Exception:
        print(f"{t}: 取得不可 (想定外の応答: {body[:80]!r})")
        continue
    rows = [(datetime.datetime.fromtimestamp(a, datetime.timezone.utc).strftime("%Y-%m-%d"), c)
            for a, c in zip(ts, closes) if c is not None]
    print(f"{t}: OK 件数={len(rows)}")
    for d, c in rows[-5:]:
        print("   ", d, c)
