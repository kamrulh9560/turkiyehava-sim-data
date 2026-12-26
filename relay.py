# TürkiyeHava SİM relay for GitHub Actions: the same job as SIM_relay_TurkiyeHava.R on the PC,
# so the data keep coming when the PC is off. Writes sim_hourly.csv and widget.json next to this file.
import csv, json, re, sys, time, datetime as dt
from zoneinfo import ZoneInfo
import requests

TZ = ZoneInfo("Europe/Istanbul")
POLS = ["PM10", "PM25", "SO2", "CO", "NO2", "O3"]
SIM_PAGE = "https://sim.csb.gov.tr/STN/STN_Report/StationDataDownloadNew"
SIM_DATA = "https://sim.csb.gov.tr/STN/STN_Report/StationDataDownloadNewData"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

stations = list(csv.DictReader(open("stations.csv", encoding="utf-8")))

def new_session():
    s = requests.Session(); s.headers["User-Agent"] = UA
    r = s.get(SIM_PAGE, timeout=(20, 90)); r.raise_for_status()
    m = re.search(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"', r.text)
    if not m: raise RuntimeError("SIM page did not return a token")
    return s, m.group(1)

def parse_time(v):
    for f in ("%Y-%m-%dT%H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %H:%M:%S"):
        try: return dt.datetime.strptime(v, f)
        except (ValueError, TypeError): pass
    return None

def fetch_batch(ses, ids, start, end):
    s, tok = ses
    body = [("__RequestVerificationToken", tok), ("StationType", "1")] + [("StationIds", i) for i in ids] + \
           [("Parameters", p) for p in POLS] + [("DataPeriods", "8"),
           ("StartDateTime", start.strftime("%d.%m.%Y %H:00")), ("EndDateTime", end.strftime("%d.%m.%Y %H:00"))]
    r = s.post(SIM_DATA, data=body, timeout=(20, 90),
               headers={"X-Requested-With": "XMLHttpRequest", "Referer": SIM_PAGE})
    j = r.json()
    if not j.get("Result"): return None
    rows = []
    for d in j["Object"]["Data"]:
        t = parse_time(d.get("ReadTime"))
        if t is None: continue
        v = {p: d.get(p) for p in POLS}
        if all(x is None for x in v.values()): continue
        rows.append({"time": t, "Stationid": d.get("Stationid"), **v})
    return rows

now = dt.datetime.now(TZ).replace(tzinfo=None)
start = dt.datetime.combine(now.date() - dt.timedelta(days=8), dt.time(0))
ses = new_session(); out = []
ids = [s["id"] for s in stations]
for k in range(0, len(ids), 30):                       # 30 stations x 8 days stays under SİM's row cap
    g = ids[k:k + 30]; d = None
    try: d = fetch_batch(ses, g, start, now)
    except Exception as e: print("batch:", e, file=sys.stderr)
    if d is None:
        try: ses = new_session(); d = fetch_batch(ses, g, start, now)
        except Exception as e: print("retry:", e, file=sys.stderr)
    if d: out += d
    time.sleep(1)
if not out: sys.exit("no SIM data downloaded")

def r1(x): return "" if x is None else f"{round(float(x), 1):g}"
with open("sim_hourly.csv", "w", encoding="utf-8", newline="") as f:
    f.write("time,Stationid," + ",".join(POLS) + "\n")
    for d in out: f.write(d["time"].strftime("%Y-%m-%d %H:%M:%S") + "," + d["Stationid"] + "," + ",".join(r1(d[p]) for p in POLS) + "\n")

# small file for phone widgets: latest 1-hour values (within 3 h of each station's last hour) and Türkiye AQI
BP = {"SO2": [0, 100, 250, 500, 850, 1100, 1500], "NO2": [0, 100, 200, 500, 1000, 2000, 3000],
      "CO": [0, 5500, 10000, 16000, 24000, 32000, 40000], "O3": [0, 120, 160, 180, 240, 700, 1700],
      "PM10": [0, 50, 100, 260, 400, 520, 620], "PM25": [0, 12, 35.4, 55.4, 150.4, 250.4, 500.4]}
IX = [0, 50, 100, 150, 200, 300, 500]
def sub_i(p, c):
    if c is None or c < 0: return None
    b = BP[p]; c = min(c, b[6]); i = 0
    while i < 5 and c > b[i + 1]: i += 1
    return round(IX[i] + (IX[i + 1] - IX[i]) * (c - b[i]) / (b[i + 1] - b[i]))
by = {}
for d in out: by.setdefault(d["Stationid"], []).append(d)
info = {s["id"]: s for s in stations}; W = []
for sid, rows in by.items():
    if sid not in info: continue
    rows.sort(key=lambda d: d["time"]); tl = rows[-1]["time"]; v = {}
    for p in POLS:
        y = [d[p] for d in rows if d[p] is not None and d["time"] > tl - dt.timedelta(hours=3)]
        v[p] = round(float(y[-1]), 1) if y else None
    si = {p: sub_i(p, v[p]) for p in POLS}; ok = {p: x for p, x in si.items() if x is not None}
    k = max(ok, key=ok.get) if ok else None
    s = info[sid]
    W.append({"id": sid, "name": s["name"], "city": s["city"], "lat": float(s["lat"]), "lon": float(s["lon"]),
              "t": tl.strftime("%Y-%m-%d %H:%M"), "aqi": ok[k] if k else None, "dom": k, **v})
json.dump({"updated": now.strftime("%Y-%m-%d %H:%M"), "stations": W}, open("widget.json", "w", encoding="utf-8"), ensure_ascii=False)
print(f"OK: {len(out)} rows from {len(by)} stations, last hour {max(d['time'] for d in out)}")
