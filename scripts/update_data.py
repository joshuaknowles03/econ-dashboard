#!/usr/bin/env python3
"""Fetch the latest economic indicators and write data.json for the dashboard.

Runs on a schedule in GitHub Actions. Uses only the Python standard library and
public sources that need no API key:
  - OECD data API: consumer price inflation (AU, CN, UK, US) and unemployment (AU, FR, JP, UK, US)
  - Eurostat API: France harmonised inflation (HICP)
  - BIS data API: central bank policy rates for all six
  - manual.json in this repository: Japan inflation, China unemployment and the
    estimates table, which have no free automatic source.
If a source fails, the figures it supplied last time are kept and the page shows
which source could not be refreshed.
"""
import csv, io, json, os, sys, urllib.request, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data.json")
MANUAL = os.path.join(ROOT, "manual.json")
START = "2023-01"
UA = "econ-dashboard (GitHub Actions; static site)"

COUNTRIES = {"AUS": "Australia", "USA": "United States", "GBR": "United Kingdom",
             "CHN": "China", "FRA": "France", "JPN": "Japan"}
BIS_AREAS = {"AU": "Australia", "US": "United States", "GB": "United Kingdom",
             "CN": "China", "XM": "France", "JP": "Japan"}

SOURCES = {
    "oecd_cpi": {"name": "OECD consumer prices", "url": "https://data-explorer.oecd.org/"},
    "oecd_unemp": {"name": "OECD monthly unemployment rates", "url": "https://data-explorer.oecd.org/"},
    "eurostat_hicp": {"name": "Eurostat HICP", "url": "https://ec.europa.eu/eurostat/web/hicp"},
    "bis_rates": {"name": "BIS central bank policy rates", "url": "https://data.bis.org/topics/CBPOL"},
    "oecd_yields": {"name": "OECD financial market rates", "url": "https://data-explorer.oecd.org/"},
}


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig")


def month_of(period):
    """'2026-10' -> '2026-10'; '2023-Q1' -> '2023-03'; '2026-12-15' -> '2026-12'."""
    p = period.strip()
    if "-Q" in p:
        y, q = p.split("-Q")
        return f"{y}-{int(q) * 3:02d}"
    return p[:7]


def sdmx_csv_rows(text):
    for row in csv.DictReader(io.StringIO(text)):
        try:
            v = float((row.get("OBS_VALUE") or "").strip())
        except ValueError:
            continue
        if v != v:  # NaN
            continue
        yield row, v


# ---------- fetchers: each returns {(country, indicator): {month: value}} ----------

def fetch_oecd_cpi():
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0/"
           f"AUS+CHN+GBR+USA.M+Q.N.CPI.PA._T.N.GY?startPeriod={START[:4]}-01&format=csvfile")
    monthly, quarterly = {}, {}
    for row, v in sdmx_csv_rows(get(url)):
        c = COUNTRIES.get(row.get("REF_AREA"))
        if not c:
            continue
        target = quarterly if row.get("FREQ") == "Q" else monthly
        target.setdefault(c, {})[month_of(row["TIME_PERIOD"])] = round(v, 1)
    out = {}
    for c in set(monthly) | set(quarterly):
        m = monthly.get(c, {})
        first_m = min(m) if m else "9999-99"
        series = {k: v for k, v in quarterly.get(c, {}).items() if k < first_m}  # quarterly only before monthly starts
        series.update(m)
        out[(c, "cpi")] = series
    return out


def fetch_oecd_unemp():
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.TPS,DSD_LFS@DF_IALFS_UNE_M,1.0/"
           f"AUS+FRA+JPN+USA+GBR.UNE_LF_M.PT_LF_SUB._Z.Y._T.Y_GE15..M?startPeriod={START}&format=csvfile")
    out = {}
    for row, v in sdmx_csv_rows(get(url)):
        c = COUNTRIES.get(row.get("REF_AREA"))
        if c:
            out.setdefault((c, "unemp"), {})[month_of(row["TIME_PERIOD"])] = round(v, 1)
    return out


def fetch_oecd_yields():
    """10-year government bond yields (IRLT) and 3-month rates (IR3TIB), monthly averages."""
    url = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/"
           f"AUS+USA+GBR+FRA+JPN+CHN.M.IRLT+IR3TIB.PA.....?startPeriod={START}&format=csvfile")
    key = {"IRLT": "y10", "IR3TIB": "y3m"}
    out = {}
    for row, v in sdmx_csv_rows(get(url)):
        c, ind = COUNTRIES.get(row.get("REF_AREA")), key.get(row.get("MEASURE"))
        if c and ind:
            out.setdefault((c, ind), {})[month_of(row["TIME_PERIOD"])] = round(v, 2)
    return out


def fetch_eurostat_hicp():
    url = ("https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr"
           f"?geo=FR&unit=RCH_A&coicop18=TOTAL&sinceTimePeriod={START}")
    d = json.loads(get(url))
    sizes = dict(zip(d["id"], d["size"]))
    if any(n != 1 for k, n in sizes.items() if k != "time"):
        raise ValueError(f"unexpected Eurostat dimensions {sizes}")
    idx = d["dimension"]["time"]["category"]["index"]
    vals = d.get("value", {})
    series = {}
    for period, pos in idx.items():
        v = vals.get(str(pos))
        if v is not None:
            series[month_of(period)] = round(float(v), 1)
    if not series:
        raise ValueError("Eurostat returned no values")
    return {("France", "cpi"): series}


def fetch_bis_rates():
    areas = "+".join(BIS_AREAS)
    out = {}
    # month-end levels for the charts
    url_m = f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/M.{areas}?startPeriod={START}&format=csv"
    for row, v in sdmx_csv_rows(get(url_m)):
        c = BIS_AREAS.get(row.get("REF_AREA"))
        if c:
            out.setdefault((c, "rate"), {})[month_of(row["TIME_PERIOD"])] = round(v, 3)
    # latest daily value, so a decision this month shows straight away
    since = (dt.date.today() - dt.timedelta(days=40)).isoformat()
    url_d = f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.{areas}?startPeriod={since}&format=csv"
    latest = {}
    for row, v in sdmx_csv_rows(get(url_d)):
        c = BIS_AREAS.get(row.get("REF_AREA"))
        day = row["TIME_PERIOD"][:10]
        if c and (c not in latest or day > latest[c][0]):
            latest[c] = (day, round(v, 3))
    for c, (day, v) in latest.items():
        out.setdefault((c, "rate"), {})[day[:7]] = v
    return out, latest


# ---------- build ----------

RATE_LABEL = {
    "Australia": "RBA cash rate target",
    "United States": "Fed funds target range, midpoint",
    "United Kingdom": "Bank of England Bank Rate",
    "China": "1-year Loan Prime Rate",
    "France": "ECB deposit facility rate (euro area)",
    "Japan": "Bank of Japan policy rate",
}
CPI_LABEL = {
    "France": "HICP, annual change (euro area measure)",
}


CURVE_SHORT = {}


def label(country, ind):
    if ind == "y10":
        return "10-year government bond yield, monthly average"
    if ind == "y3m":
        return "3-month interbank rate, monthly average"
    if ind == "curve":
        return "10-year yield minus " + CURVE_SHORT.get(country, "3-month rate")
    if ind == "rate":
        return RATE_LABEL[country]
    if ind == "cpi":
        return CPI_LABEL.get(country, "CPI, annual change")
    return "Unemployment rate, seasonally adjusted"


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    old = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            old = json.load(f)
    with open(MANUAL) as f:
        manual = json.load(f)

    old_series = {}
    for r in old.get("history", []):
        old_series.setdefault((r["country"], r["indicator"]), {})[r["date"]] = r["value"]
    old_meta = {(r["country"], r["indicator"]): r for r in old.get("latest", [])}
    old_status = {s["key"]: s for s in old.get("status", [])}

    series, src_of, status, rate_days = {}, {}, [], {}
    jobs = [("oecd_cpi", fetch_oecd_cpi), ("oecd_unemp", fetch_oecd_unemp),
            ("eurostat_hicp", fetch_eurostat_hicp), ("bis_rates", fetch_bis_rates),
            ("oecd_yields", fetch_oecd_yields)]
    for key, fn in jobs:
        prev = old_status.get(key, {})
        try:
            res = fn()
            if key == "bis_rates":
                res, rate_days = res
            if not res:
                raise ValueError("no data returned")
            for k, s in res.items():
                series[k] = s
                src_of[k] = key
            status.append({"key": key, **SOURCES[key], "ok": True, "checked": now, "last_ok": now})
            print(f"ok   {key}: {len(res)} series")
        except Exception as e:  # keep what we had last time
            status.append({"key": key, **SOURCES[key], "ok": False, "checked": now,
                           "last_ok": prev.get("last_ok"), "error": f"{type(e).__name__}: {e}"[:200]})
            print(f"FAIL {key}: {e}", file=sys.stderr)

    # hand-kept series
    for m in manual.get("series", []):
        k = (m["country"], m["indicator"])
        series[k] = {d: v for d, v in m["values"].items()}
        src_of[k] = "manual"

    # anything still missing: keep last good copy
    kept = set()
    for k, s in old_series.items():
        if k not in series:
            series[k] = s
            src_of[k] = old_meta.get(k, {}).get("source_key", "kept")
            kept.add(k)

    # yield curve: 10-year minus 3-month; where no 3-month rate exists, the policy rate stands in
    for c in COUNTRIES.values():
        y10 = series.get((c, "y10"))
        if not y10:
            continue
        short = series.get((c, "y3m")) or {}
        pol = series.get((c, "rate")) or {}
        curve = {}
        for d, v in y10.items():
            sv = short.get(d, pol.get(d))
            if sv is not None:
                curve[d] = round(v - sv, 2)
        if curve:
            series[(c, "curve")] = curve
            src_of[(c, "curve")] = src_of.get((c, "y10"))
            if not short:
                CURVE_SHORT[c] = "policy rate"

    history, latest = [], []
    man_meta = {(m["country"], m["indicator"]): m for m in manual.get("series", [])}
    for (c, ind), s in sorted(series.items()):
        for d in sorted(s):
            if d >= START:
                history.append({"country": c, "indicator": ind, "date": d, "value": s[d]})
        if not s:
            continue
        last = max(s)
        sk = src_of.get((c, ind))
        if sk == "manual":
            mm = man_meta[(c, ind)]
            src_name, src_url, note = mm["source"], mm.get("url", ""), mm.get("note", "")
        elif sk in SOURCES:
            src_name, src_url, note = SOURCES[sk]["name"], SOURCES[sk]["url"], ""
        else:
            o = old_meta.get((c, ind), {})
            src_name, src_url, note = o.get("source", ""), o.get("url", ""), o.get("note", "")
        period = last
        if ind == "rate" and c in rate_days:
            period = rate_days[c][0]
        if (c, ind) in kept and old_meta.get((c, ind), {}).get("period"):
            period = old_meta[(c, ind)]["period"]
        latest.append({"country": c, "indicator": ind, "measure": label(c, ind), "value": s[last],
                       "period": period, "source": src_name, "url": src_url, "source_key": sk,
                       "auto": sk in SOURCES, "stale": (c, ind) in kept, "note": note})

    for m in manual.get("latest_only", []):
        latest.append({**m, "auto": False, "source_key": "manual"})

    data = {"generated_at": now, "latest": latest, "history": history,
            "estimates": manual.get("estimates", []), "status": status}
    with open(OUT, "w") as f:
        json.dump(data, f, indent=1)
    print(f"wrote {OUT}: {len(latest)} latest figures, {len(history)} history points")
    # fail the run only if every automatic source failed, so a broken day is visible
    if not any(s["ok"] for s in status):
        sys.exit(1)


if __name__ == "__main__":
    main()
