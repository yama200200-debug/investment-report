import os, sys, json, time, re, html, datetime as dt, urllib.request, urllib.parse

TODAY = dt.date.today()
NOW = dt.datetime.now().isoformat(timespec="seconds")
START = (TODAY - dt.timedelta(days=1096)).isoformat()
UA = os.environ.get("SEC_USER_AGENT", "")

# 仮置き: (系列ID, stale許容日数=as_ofからの経過日数)。後から変更可能
FRED = [
    ("PCEPILFE", 100), ("CPILFESL", 75), ("UNRATE", 75), ("PAYEMS", 75),
    ("FEDFUNDS", 75), ("INDPRO", 75), ("DGS2", 10), ("BAMLH0A0HYM2", 5),
    ("PMAIZMTUSDM", 100), ("PWHEAMTUSDM", 100), ("PSOYBUSDM", 100),
    ("IGREA", 100),  # 参考表示のみ(weights.jsonに入れない)
]
ONI_STALE = 100
TSMC_STALE = 60

# 枠のみ(取得しない): (ID, status, note)
SLOTS = [
    ("BDRY", "missing", "取得元・規約未確認のため初期実装では取得しない"),
    ("TAIWAN_EXPORT_ORDERS", "missing", "手入力CSVの読み込みは次の手順"),
    ("CAPEX_GUIDANCE", "missing", "対象企業と数値化ルール未決定"),
    ("KBW_BKX", "excluded", "規約未解決のため対象外(重み0)"),
]

def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")

def rec(id_, value=None, as_of=None, source="", status="missing", note="", history=None):
    return {"id": id_, "value": value, "as_of": as_of, "fetched_at": NOW,
            "source": source, "status": status, "note": note,
            "history_3y": history or []}

def judge(as_of, stale_days):
    age = (TODAY - dt.date.fromisoformat(as_of)).days
    return ("ok" if age <= stale_days else "stale"), age

def fred_one(key, sid, stale_days):
    q = urllib.parse.urlencode({"series_id": sid, "api_key": key,
                                "file_type": "json", "observation_start": START})
    try:
        obs = json.loads(get("https://api.stlouisfed.org/fred/series/observations?" + q))["observations"]
        h = [[o["date"], float(o["value"])] for o in obs if o["value"] not in (".", "")]
        if not h:
            return rec(sid, source="FRED", note="データなし")
        d, v = h[-1]
        st, age = judge(d, stale_days)
        return rec(sid, v, d, "FRED", st, f"経過{age}日", h)
    except Exception as e:
        return rec(sid, source="FRED", note=type(e).__name__)

def oni():
    rid, src = "ONI", "NOAA CPC"
    try:
        seasons = ["DJF","JFM","FMA","MAM","AMJ","MJJ","JJA","JAS","ASO","SON","OND","NDJ"]
        h, last = [], ""
        for ln in get("https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt").splitlines():
            p = ln.split()
            if len(p) >= 4 and p[0] in seasons:
                d = dt.date(int(p[1]), seasons.index(p[0]) + 1, 1).isoformat()
                if d >= START:
                    h.append([d, float(p[3])])
                last = f"{p[0]} {p[1]}"
        if not h:
            return rec(rid, source=src, note="データなし")
        st, age = judge(h[-1][0], ONI_STALE)
        return rec(rid, h[-1][1], h[-1][0], src, st, f"{last} 経過{age}日", h)
    except Exception as e:
        return rec(rid, source=src, note=type(e).__name__)

def tsmc_ir():
    import ssl
    rid, src = "TSMC_REV_MONTHLY", "investor.tsmc.com"
    MON = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6, "Jul": 7,
           "Aug": 8, "Sep": 9, "Sept": 9, "Oct": 10, "Nov": 11, "Dec": 12}
    pat = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\.?\s+([\d,]{5,})\s+(-?[\d.]+)\s*%")
    rows, notes = {}, []
    for y in range(TODAY.year - 3, TODAY.year + 1):
        url = "https://investor.tsmc.com/english/monthly-revenue/%d" % y
        hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
               "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
               "Accept-Language": "en-US,en;q=0.9",
               "Referer": "https://investor.tsmc.com/english/monthly-revenue/2025"}
        body = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers=hdr)
                with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
                    body = r.read().decode("utf-8", "replace")
                break
            except Exception as e:
                notes.append("%d:%s" % (y, type(e).__name__))
                time.sleep(2)
        if body is None:
            continue
        t = re.sub(r"<[^>]+>", " ", body)
        t = re.sub(r"&nbsp;|\s+", " ", t)
        seen = set()
        for m in pat.finditer(t):
            mo = MON[m.group(1)]
            if mo in seen:
                continue
            seen.add(mo)
            rows["%d-%02d" % (y, mo)] = (int(m.group(2).replace(",", "")), float(m.group(3)))
        time.sleep(0.5)
    keys = sorted(rows)
    if len(keys) < 24:
        return rec(rid, source=src, note="too few months: %d %s" % (len(keys), notes))
    hist = [[_me4(k), rows[k][0]] for k in keys[-36:]]
    last = keys[-1]
    st, age = judge(_me4(last), TSMC_STALE)
    note = "NT$ million yoy%%=%s months=%d age=%dd retry_notes=%s" % (rows[last][1], len(hist), age, notes)
    return rec(rid, rows[last][0], _me4(last), src, st, note, hist)


def tsmc_twse():
    import ssl
    rid, src = "TSMC_REV_MONTHLY", "TWSE OpenAPI t187ap05_L"
    K_CODE = "\u516c\u53f8\u4ee3\u865f"
    K_YM = "\u8cc7\u6599\u5e74\u6708"
    K_REV = "\u71df\u696d\u6536\u5165-\u7576\u6708\u71df\u6536"
    K_YOY = "\u71df\u696d\u6536\u5165-\u53bb\u5e74\u540c\u6708\u589e\u6e1b(%)"
    K_MOM = "\u71df\u696d\u6536\u5165-\u4e0a\u6708\u6bd4\u8f03\u589e\u6e1b(%)"
    try:
        ctx = ssl.create_default_context()
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
        req = urllib.request.Request("https://openapi.twse.com.tw/v1/opendata/t187ap05_L", headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
            data = json.loads(r.read().decode("utf-8-sig"))
        hits = [d for d in data if str(d.get(K_CODE, "")).strip() == "2330"]
        if len(hits) != 1:
            return rec(rid, source=src, note="twse hits=%d" % len(hits))
        h = hits[0]
        m = re.match(r"^(\d{2,3})(\d{2})$", str(h[K_YM]).strip())
        if not m:
            return rec(rid, source=src, note="bad year-month: " + str(h[K_YM]))
        as_of = _me4("%04d-%s" % (int(m.group(1)) + 1911, m.group(2)))
        value = round(float(str(h[K_REV]).replace(",", "")) / 1000, 3)
        yoy = round(float(h[K_YOY]), 2)
        mom = round(float(h[K_MOM]), 2)
        st, age = judge(as_of, TSMC_STALE)
        return rec(rid, value, as_of, src, st, "NT$ million yoy%%=%s mom%%=%s age=%dd history=none display_only_weight_0" % (yoy, mom, age), [])
    except Exception as e:
        return rec(rid, source=src, note="error: " + type(e).__name__ + ": " + str(e)[:100])

def tsmc():
    r = tsmc_twse()
    if r["status"] == "ok":
        return r
    r2 = tsmc_ir()
    if r2["status"] in ("ok", "stale"):
        r2["note"] = "fallback_from_twse(" + str(r.get("note", "")) + ") " + str(r2.get("note", ""))
        return r2
    return r

TAIWAN_CSV_PATH = "taiwan_export_orders.csv"
TAIWAN_OK_STATUS = "confirmed"  # 仮置き・要確認

def taiwan_csv():
    import csv
    id_ = "TAIWAN_EXPORT_ORDERS"
    if not os.path.exists(TAIWAN_CSV_PATH):
        return rec(id_, status="missing", note="手入力CSVが見つからない")
    try:
        with open(TAIWAN_CSV_PATH, encoding="utf-8-sig", newline="") as f:
            rows = [r for r in csv.DictReader(f)
                    if (r.get("status") or "").strip() == TAIWAN_OK_STATUS
                    and (r.get("month") or "").strip()
                    and (r.get("orders_total") or "").strip()]
        if not rows:
            return rec(id_, status="missing", note="手入力CSVに有効行なし")
        last = max(rows, key=lambda r: r["month"].strip())
        value = float(last["orders_total"].replace(",", ""))
        note = "unit=%s yoy_pct=%s release_date=%s" % (
            (last.get("unit") or "").strip(),
            (last.get("yoy_pct") or "").strip(),
            (last.get("release_date") or "").strip())
        return rec(id_, value=value, as_of=last["month"].strip(),
                   source="manual:taiwan_export_orders.csv",
                   status="manual", note=note)
    except Exception as e:
        return rec(id_, status="missing", note="手入力CSV読込エラー: " + str(e))


# ---- v4追加: 表示のみ・重み0(仮置き) ----
TW_URL4 = "https://service.moea.gov.tw/EE520/opendata/b.csv"
TW_ITEM4 = "\u5916\u92b7\u8a02\u55ae\u91d1\u984d"
CAPEX4 = [("MSFT", "0000789019", "PaymentsToAcquirePropertyPlantAndEquipment"),
          ("GOOGL", "0001652044", "PaymentsToAcquirePropertyPlantAndEquipment"),
          ("AMZN", "0001018724", "PaymentsToAcquireProductiveAssets"),
          ("META", "0001326801", "PaymentsToAcquirePropertyPlantAndEquipment")]

def _g4(url, headers):
    import urllib.request, ssl
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context()) as r:
        return r.read()

def _me4(ym):
    import datetime
    y, m = int(ym[:4]), int(ym[5:7])
    return (datetime.date(y + (m // 12), m % 12 + 1, 1) - datetime.timedelta(days=1)).isoformat()

def taiwan_auto():
    import csv, io, re
    id_ = "TAIWAN_ORDERS_AUTO"
    try:
        text = _g4(TW_URL4, {"User-Agent": "Mozilla/5.0"}).decode("utf-8-sig", "replace")
        series = []
        for r in list(csv.reader(io.StringIO(text)))[1:]:
            if len(r) < 3 or not r[0].startswith(TW_ITEM4):
                continue
            m = re.match(r"^(\d{2,3})(\d{2})$", r[1].strip())
            if not m:
                continue
            try:
                series.append(("%04d-%s" % (int(m.group(1)) + 1911, m.group(2)), float(r[2])))
            except ValueError:
                continue
        series.sort()
        if len(series) < 14:
            return rec(id_, status="missing", note="too few rows")
        d = dict(series)
        ym, val = series[-1]
        prev = d.get("%d-%s" % (int(ym[:4]) - 1, ym[5:7]))
        yoy = round((val / prev - 1) * 100, 1) if prev else None
        hist = [[_me4(a), b] for a, b in series[-36:]]
        st, age = judge(_me4(ym), 60)
        return rec(id_, value=val, as_of=_me4(ym), source=TW_URL4, status=st,
                   note="USD million, yoy%%=%s, display_only_weight_0" % yoy, history=hist)
    except Exception as e:
        return rec(id_, status="missing", note="error: " + type(e).__name__ + ": " + str(e)[:100])

def _q4(entries):
    import datetime
    d = {}
    for e in entries:
        if e.get("form") not in ("10-Q", "10-K"):
            continue
        try:
            s0 = datetime.date.fromisoformat(e["start"]); en = datetime.date.fromisoformat(e["end"])
        except Exception:
            continue
        k = (s0, en)
        if k not in d or e.get("filed", "") >= d[k][1]:
            d[k] = (e["val"], e.get("filed", ""))
    q = {}
    for (s0, e), (v, _) in d.items():
        if 80 <= (e - s0).days <= 100:
            q[e] = v
    for (s0, e), (v, _) in d.items():
        if 100 < (e - s0).days <= 380 and e not in q:
            for (s2, e2), (v2, _) in d.items():
                if s2 == s0 and 80 <= (e - e2).days <= 100:
                    q[e] = v - v2
                    break
    return q

def capex_big4():
    import json
    id_ = "AI_CAPEX_BIG4"
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua:
        return rec(id_, status="missing", note="SEC_USER_AGENT not set")
    per, notes = {}, []
    for name, cik, tag in CAPEX4:
        try:
            body = _g4("https://data.sec.gov/api/xbrl/companyconcept/CIK%s/us-gaap/%s.json" % (cik, tag), {"User-Agent": ua})
            j = json.loads(body.decode("utf-8"))
            items = [i for i in j.get("units", {}).get("USD", []) if i.get("end", "") >= "2022-01-01"]
            per[name] = _q4(items)
        except Exception as e:
            notes.append(name + " " + type(e).__name__)
        time.sleep(0.3)
    if len(per) < 4:
        return rec(id_, status="missing", note="companies_ok=%s %s" % (sorted(per), notes))
    ends = sorted(set(per["MSFT"]) & set(per["GOOGL"]) & set(per["AMZN"]) & set(per["META"]))
    if not ends:
        return rec(id_, status="missing", note="no common quarter")
    tot = {e: sum(per[n][e] for n in per) for e in ends}
    last = ends[-1]
    prev = None
    for e2 in ends:
        if abs((last - e2).days - 365) <= 10:
            prev = tot[e2]
    yoy = round((tot[last] / prev - 1) * 100, 1) if prev else None
    hist = [[e.isoformat(), round(tot[e] / 1e9, 3)] for e in ends[-12:]]
    by = {n: round(per[n][last] / 1e9, 3) for n in sorted(per)}
    st, age = judge(last.isoformat(), 150)
    return rec(id_, value=round(tot[last] / 1e9, 3), as_of=last.isoformat(), source="SEC EDGAR XBRL companyconcept",
               status=st, note="USD billion actual cash capex (not guidance), yoy%%=%s, %s, display_only_weight_0" % (yoy, by), history=hist)

# ---- v4 add: World Bank Pink Sheet, display only, weight 0 (tentative) ----
WB_URL4 = "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
WB_COLS4 = [("WB_WHEAT_HRW", "Wheat, US HRW"), ("WB_MAIZE", "Maize"), ("WB_SOYBEANS", "Soybeans")]

def wb_pink():
    import zipfile, io, re
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    src = "The World Bank: Commodity Price Data (The Pink Sheet)"
    ids = [a for a, _ in WB_COLS4]
    try:
        z = zipfile.ZipFile(io.BytesIO(_g4(WB_URL4, {"User-Agent": "Mozilla/5.0"})))
        ss = [("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
              for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)]
        wbx = ET.fromstring(z.read("xl/workbook.xml"))
        rid = [s.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
               for s in wbx.find("m:sheets", ns) if s.attrib["name"] == "Monthly Prices"][0]
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        tgt = [r.attrib["Target"] for r in rels if r.attrib["Id"] == rid][0]
        sh = ET.fromstring(z.read("xl/" + tgt.lstrip("/").replace("xl/", "")))
        rows = {}
        for row in sh.find("m:sheetData", ns):
            cells = {}
            for c in row:
                col = re.match(r"[A-Z]+", c.attrib["r"]).group(0)
                v = c.find("m:v", ns)
                if v is None:
                    continue
                cells[col] = ss[int(v.text)] if c.attrib.get("t") == "s" else v.text
            rows[int(row.attrib["r"])] = cells
        hdr = rows[5]
        out = []
        for id_, name in WB_COLS4:
            cols = [k for k, v in hdr.items() if v.strip() == name]
            if len(cols) != 1:
                out.append(rec(id_, source=src, note="column not found: " + name))
                continue
            col, h = cols[0], []
            for r in sorted(rows):
                if r < 7:
                    continue
                m = re.match(r"^(\d{4})M(\d{2})$", rows[r].get("A", ""))
                try:
                    val = float(rows[r][col])
                except (KeyError, ValueError):
                    continue
                if m:
                    h.append([_me4("%s-%s" % (m.group(1), m.group(2))), val])
            h = h[-36:]
            if not h:
                out.append(rec(id_, source=src, note="no data"))
                continue
            st, age = judge(h[-1][0], 75)
            out.append(rec(id_, h[-1][1], h[-1][0], src, st, "USD/mt %s age=%dd display_only_weight_0" % (name, age), h))
        return out
    except Exception as e:
        return [rec(i, source=src, note="error: " + type(e).__name__ + ": " + str(e)[:100]) for i in ids]

SHIPPING_PPI_IDS = ("PCU483111483111", "WPU30130101")

def shipping_ppi(key):
    r = None
    for sid in SHIPPING_PPI_IDS:
        r = fred_one(key, sid, 75)
        if r["status"] in ("ok", "stale"):
            break
        time.sleep(0.3)
    h = r.get("history_3y") or []
    yoy = None
    if h:
        last_d = dt.date.fromisoformat(h[-1][0])
        for d, v in h:
            if abs((last_d - dt.date.fromisoformat(d)).days - 365) <= 20 and v:
                yoy = round((h[-1][1] / v - 1) * 100, 2)
    r["id"] = "SHIPPING_PPI"
    r["note"] = (str(r.get("note", "")) + " FRED:" + sid + " yoy%=" + str(yoy) + " display_only_weight_0").strip()
    return r

key = os.environ.get("FRED_API_KEY", "")
if not key:
    sys.exit("FRED_API_KEY が未設定です")
out = []
for sid, sd in FRED:
    out.append(fred_one(key, sid, sd))
    time.sleep(0.3)
EXTRA = [("VIX", "VIXCLS", 10), ("WTI", "DCOILWTICO", 10), ("USDJPY", "DEXJPUS", 14), ("LONG_RATE", "DGS10", 10)]
for name, sid, sd in EXTRA:
    r = fred_one(key, sid, sd)
    r["id"] = name
    r["note"] = (str(r.get("note", "")) + " FRED:" + sid).strip()
    out.append(r)
    time.sleep(0.3)
out.append(oni())
out.append(shipping_ppi(key))
out.append(tsmc())
out.append(taiwan_csv())
out.append(taiwan_auto())
out.append(capex_big4())
out.extend(wb_pink())
for sid, st, note in SLOTS:
    if sid == "TAIWAN_EXPORT_ORDERS":
        continue
    out.append(rec(sid, status=st, note=note))

os.makedirs("output", exist_ok=True)
path = f"output/raw_{TODAY.isoformat()}.json"
with open(path, "w", encoding="utf-8") as f:
    json.dump({"generated_at": NOW, "records": out}, f, ensure_ascii=False, indent=1)
for r in out:
    print(f"{r['status']:<9}{r['id']:<22}{r['value']}  {r['as_of']}  {r['note']}")
print("保存:", path)
