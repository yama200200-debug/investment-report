"""逆相関の確認(読み取りと計算のみ)。条件は結果を見る前に固定(仮置き)。"""
import datetime as dt, io, json, re, sys, time, os
from urllib.parse import urljoin
import pandas as pd
import requests

JP = ["7013","7201","2914","3197","4004","6723","8035","3350","9983","6506","2413","2602","6594"]
US = ["MU","TSLA","DRI","AMD"]
THRESHOLD, DAYS, HALF, MIN_DAYS = -0.3, 250, 125, 100
UA = {"User-Agent": "Mozilla/5.0"}
JPX = "https://www.jpx.co.jp/markets/statistics-equities/misc/01.html"

def get(url, **kw):
    for i in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=30, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if i == 2: raise
            time.sleep(3 * (i + 1))

def topix100():
    link = re.search(r'href="([^"]*data_j\.xlsx?)"', get(JPX).text).group(1)
    df = pd.read_excel(io.BytesIO(get(urljoin(JPX, link)).content), dtype=str)
    codes = df[df["規模区分"].isin(["TOPIX Core30", "TOPIX Large70"])]["コード"].tolist()
    if not 90 <= len(codes) <= 110: sys.exit(f"TOPIX100の件数が想定外: {len(codes)}")
    return codes

def sp100():
    html = get("https://en.wikipedia.org/wiki/S%26P_100").text
    for t in pd.read_html(io.StringIO(html)):
        if "Symbol" in t.columns and 90 <= len(t) <= 110:
            return [str(s).replace(".", "-") for s in t["Symbol"]]
    sys.exit("S&P100の一覧が読めません")

def returns(symbol):
    res = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
              params={"range": "2y", "interval": "1d"}).json()["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", 0)
    idx = [dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date() for t in res["timestamp"]]
    s = pd.Series(res["indicators"]["adjclose"][0]["adjclose"], index=idx, dtype=float).dropna()
    return s[~s.index.duplicated(keep="last")].pct_change().dropna()

def residual(y, m):
    return y - y.cov(m) / m.var() * m

def pair(a, b, m):
    d = pd.concat([a, b, m], axis=1, join="inner").dropna().tail(DAYS)
    d.columns = ["a", "b", "m"]
    parts = [d.iloc[:-HALF], d.iloc[-HALF:]]
    if min(len(p) for p in parts) < MIN_DAYS: return None
    raw = [float(p.a.corr(p.b)) for p in parts]
    res = [float(residual(p.a, p.m).corr(residual(p.b, p.m))) for p in parts]
    return {"raw": [round(x, 3) for x in raw], "residual": [round(x, 3) for x in res],
            "pass": all(x <= THRESHOLD for x in raw)}

def run(targets, universe, market, suffix, fetch=returns):
    data, failed = {}, []
    for c in sorted(set(targets) | set(universe)):
        try: data[c] = fetch(c + suffix)
        except Exception as e: failed.append([c, type(e).__name__])
        if fetch is returns: time.sleep(0.5)
    m = fetch(market)
    out = {}
    for t in targets:
        if t not in data:
            out[t] = {"status": "取得失敗"}; continue
        rows = [(c, pair(data[t], data[c], m)) for c in universe if c != t and c in data]
        rows = [(c, r) for c, r in rows if r]
        if not rows:
            out[t] = {"status": "データ不足"}; continue
        lowest = sorted(rows, key=lambda x: max(x[1]["raw"]))[:5]
        passed = [{"code": c, **r} for c, r in rows if r["pass"]]
        out[t] = {"status": "該当あり" if passed else "該当なし", "compared": len(rows),
                  "passed": passed, "lowest5": [{"code": c, **r} for c, r in lowest]}
    got = sum(c in data for c in universe)
    return {"targets": out, "universe": len(universe), "fetched": got, "failed": failed,
            "complete": got >= 0.9 * len(universe)}

def main():
    result = {"run_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
              "rule": {"days": DAYS, "half": HALF, "threshold": THRESHOLD, "pass": "前半と後半の両方"},
              "jp": run(JP, topix100(), "^N225", ".T"),
              "us": run(US, sp100(), "^GSPC", "")}
    os.makedirs("results", exist_ok=True)
    with open("results/inverse_corr_test.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    for k in ("jp", "us"):
        r = result[k]
        print(k, "取得", r["fetched"], "/", r["universe"], "完全" if r["complete"] else "不完全")
        for t, v in r["targets"].items(): print(" ", t, v["status"], len(v.get("passed", [])))

if __name__ == "__main__":
    main()
