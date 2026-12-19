#!/usr/bin/env python3
"""Fetch prices for one broad-market ETF per country and write prices.json.

All six are US-listed iShares/SPDR funds, so one free source covers them and
prices are in US dollars. Main source: Yahoo Finance's public chart feed (no key).
Fallback: Stooq's free quote CSV (no key, end of day or delayed). If both fail
for a fund, the last good price is kept and marked as stale.
"""
import csv, io, json, os, sys, urllib.request, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "prices.json")
UA = "Mozilla/5.0 (econ-dashboard; GitHub Actions)"

FUNDS = [
    ("Australia", "EWA", "iShares MSCI Australia ETF"),
    ("United States", "SPY", "SPDR S&P 500 ETF Trust"),
    ("United Kingdom", "EWU", "iShares MSCI United Kingdom ETF"),
    ("China", "MCHI", "iShares MSCI China ETF"),
    ("France", "EWQ", "iShares MSCI France ETF"),
    ("Japan", "EWJ", "iShares MSCI Japan ETF"),
]


def get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig")


def iso(ts):
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).isoformat().replace("+00:00", "Z")


def from_yahoo(sym):
    d = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1mo&interval=1d"))
    res = d["chart"]["result"][0]
    meta = res["meta"]
    price = float(meta["regularMarketPrice"])
    closes = res.get("indicators", {}).get("quote", [{}])[0].get("close") or []
    stamps = res.get("timestamp") or []
    spark = [{"t": iso(t), "c": round(c, 2)} for t, c in zip(stamps, closes) if c is not None]
    prev = meta.get("previousClose") or meta.get("chartPreviousClose")
    # previous close = the last daily close before today's session
    if len(spark) >= 2 and spark[-1]["t"][:10] == iso(meta["regularMarketTime"])[:10]:
        prev = spark[-2]["c"]
    return {"price": round(price, 2), "prev_close": round(float(prev), 2) if prev else None,
            "as_of": iso(meta["regularMarketTime"]), "currency": meta.get("currency", "USD"),
            "spark": spark, "source": "Yahoo Finance"}


def monthly_history(sym, start="2023-01-01"):
    """Month-end closes since the start of the dashboard's charts."""
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    p2 = int(dt.datetime.now(dt.timezone.utc).timestamp())
    d = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1={p1}&period2={p2}&interval=1mo"))
    res = d["chart"]["result"][0]
    closes = res.get("indicators", {}).get("quote", [{}])[0].get("close") or []
    out = {}
    for t, c in zip(res.get("timestamp") or [], closes):
        if c is not None:
            out[iso(t)[:7]] = round(c, 2)
    if not out:
        raise ValueError("no monthly closes")
    return [{"date": k, "close": v} for k, v in sorted(out.items())]


def from_stooq(sym):
    text = get(f"https://stooq.com/q/l/?s={sym.lower()}.us&f=sd2t2ohlcv&h&e=csv")
    row = next(csv.DictReader(io.StringIO(text)))
    close = float(row["Close"])
    return {"price": round(close, 2), "prev_close": None, "as_of": row["Date"],  # date only: Stooq times are not in UTC "currency": "USD",
            "spark": [], "source": "Stooq"}


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    old = {}
    if os.path.exists(OUT):
        with open(OUT) as f:
            old = {q["ticker"]: q for q in json.load(f).get("quotes", [])}
    quotes, ok = [], 0
    for country, sym, name in FUNDS:
        q, errs = None, []
        for fn in (from_yahoo, from_stooq):
            try:
                q = fn(sym)
                break
            except Exception as e:
                errs.append(f"{fn.__name__}: {type(e).__name__}: {e}"[:150])
        base = {"country": country, "ticker": sym, "name": name}
        try:
            monthly = monthly_history(sym)
        except Exception as e:
            monthly = old.get(sym, {}).get("monthly") or []
            print(f"note {sym}: monthly history kept from last run ({e})", file=sys.stderr)
        if q:
            q["monthly"] = monthly
            ok += 1
            if not q["spark"] and old.get(sym, {}).get("spark"):
                q["spark"] = old[sym]["spark"]
            quotes.append({**base, **q, "stale": False, "checked": now})
            print(f"ok   {sym} {q['price']} ({q['source']})")
        else:
            prev = old.get(sym, {})
            quotes.append({**base, **{k: v for k, v in prev.items() if k not in base},
                           "stale": True, "checked": now, "error": "; ".join(errs)})
            print(f"FAIL {sym}: {errs}", file=sys.stderr)
    with open(OUT, "w") as f:
        json.dump({"generated_at": now, "quotes": quotes}, f, indent=1)
    if ok == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
