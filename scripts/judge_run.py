import datetime
import json
import os
import re
import urllib.parse
import urllib.request

SRC = "data/channel_predictions.json"
OUT = "data/prediction_results.json"
HORIZON = 5        # 営業日(仮置き)
THRESHOLD = 0.0    # 騰落率%(未決定・仮置き)
WRITE = os.environ.get("WRITE", "false") == "true"

EXCLUDE = {"NI225", "SOX", "USDJPY", "ALLCAN", "IPO", "CASH", "PRIVATE", "IDR", "CL", "WTI", "USD", "GOLD", "BTC"}
NAME_MAP = {
    "キオクシア": "285A.T",
    "東宝": "9602.T",
    "エヌビディア": "NVDA",
    "サムスン電子": "005930.KS",
    "ソニーフィナンシャルグループ": "8729.T",
}


def base_name(name):
    return re.split(r"[（(]|\s*理由", name)[0].strip()


def resolve(rec):
    if rec.get("video_id") in {"Yust1Y6P7XY", "E1v0XLPH8B8", "1lIcDM00vT4", "Wh6AyRHNuVU"}:
        return None, "対象外(仮置き)"
    nm = base_name(rec["name"])
    code = (rec.get("code") or "").strip()
    if nm in NAME_MAP:
        return NAME_MAP[nm], None
    if code in EXCLUDE:
        return None, "対象外(仮置き)"
    if re.fullmatch(r"\d{3}[0-9A-Z]", code):
        return code + ".T", None
    if re.fullmatch(r"[A-Z]{1,5}([.-][AB])?", code):
        return code.replace(".", "-"), None
    return None, "判定不能(コード不明)"


def fetch(t):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(t) + "?range=6mo&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    body = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    res = json.loads(body)["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", 0)
    rows = []
    for ts, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
        if c is not None:
            d = datetime.datetime.fromtimestamp(ts + off, datetime.timezone.utc)
            rows.append((d.strftime("%Y-%m-%d"), c))
    return rows, (res["meta"].get("longName") or res["meta"].get("shortName"))


def posted_date(s):
    # 「2026年12月4日」と「2026-12-03」の両形式に対応。どちらでもなければ None を返す(止めない)
    s = (s or "").strip()
    m = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", s) or re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if not m:
        return None
    y, mo, d = map(int, m.groups())
    return "%04d-%02d-%02d" % (y, mo, d)


recs = json.load(open(SRC, encoding="utf-8"))
try:
    done = json.load(open(OUT, encoding="utf-8"))
except FileNotFoundError:
    done = []
keys = {r["key"] for r in done}
cache = {}
stats = {"追記対象": 0, "既存": 0, "待機": 0, "対象外": 0, "判定不能": 0}
new = []

for r in recs:
    t, why = resolve(r)
    nm = base_name(r["name"])
    if t is None:
        stats["対象外" if why.startswith("対象外") else "判定不能"] += 1
        print(f"- {nm} / code={r.get('code')!r}: {why}")
        continue
    key = f"{r['video_id']}|{t}"
    if key in keys:
        stats["既存"] += 1
        continue
    if t not in cache:
        try:
            cache[t] = fetch(t)
        except Exception as e:
            cache[t] = None
            print(f"{t}: 取得不可 ({e})")
    if cache[t] is None:
        stats["判定不能"] += 1
        continue
    rows = cache[t][0]
    pd = posted_date(r["posted"])
    if pd is None:
        stats["判定不能"] += 1
        print(f"- {nm} / posted={r.get('posted')!r}: 判定不能(投稿日の形式不明)")
        continue
    i = next((k for k, (d, _) in enumerate(rows) if d >= pd), None)
    if i is None or i + HORIZON >= len(rows):
        stats["待機"] += 1
        continue
    bd, bc = rows[i]
    td, tc = rows[i + HORIZON]
    ret = (tc / bc - 1) * 100
    if r["dir"] == "up":
        result = "的中" if ret > THRESHOLD else ("引分" if ret == THRESHOLD else "外れ")
    else:
        result = "的中" if ret < -THRESHOLD else ("引分" if ret == -THRESHOLD else "外れ")
    new.append({
        "key": key, "video_id": r["video_id"], "channel": r["channel"],
        "posted": r["posted"], "name": nm, "ticker": t, "dir": r["dir"],
        "base_date": bd, "base_close": bc, "target_date": td, "target_close": tc,
        "ret_pct": round(ret, 2), "result": result,
        "judged_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })
    stats["追記対象"] += 1
    print(f"追記予定: {nm} / code={r.get('code')!r} -> {t} ({cache[t][1]}) / {r['dir']} / 投稿{pd} / {bd}→{td} {ret:+.1f}% {result}")

print("--- Yahoo名の確認 ---")
for t, v in cache.items():
    print(t, "->", v[1] if v else "取得不可")
print("--- 集計 ---", stats)

if WRITE and new:
    allrows = done + new
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in allrows) + "\n]\n")
    print(f"{OUT} に {len(new)} 件追記")
else:
    print("書き込みなし (WRITE=false または追記対象0件)")
