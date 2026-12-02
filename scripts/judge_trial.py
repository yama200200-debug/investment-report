import urllib.request

TICKERS = ["7203.jp", "6920.jp", "5344.jp", "nvda.us",
           "spy.us", "brk-b.us", "^nkx", "usdjpy"]

for t in TICKERS:
    url = f"https://stooq.com/q/d/l/?s={t}&i=d"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        body = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except Exception as e:
        print(f"{t}: 取得不可 ({e})")
        continue
    if "Exceeded the daily hits limit" in body:
        print(f"{t}: 上限超過")
        continue
    lines = body.strip().splitlines()
    if len(lines) < 2 or not lines[0].lower().startswith("date"):
        print(f"{t}: 取得不可 (CSVではない応答: {body[:80]!r})")
        continue
    print(f"{t}: OK 行数={len(lines)-1}")
    for row in lines[-5:]:
        print("   ", row)
