#!/usr/bin/env python3
"""Surenka sužaistų rungtynių rezultatus iš football-data.org ir įrašo į results.csv.

Reikalingas kintamasis: FOOTBALL_DATA_KEY (GitHub Secret). Be rakto skriptas nieko nedaro.
Neprivalomi: DAYS (kiek dienų atgal, numatyta 3).

results.csv stulpeliai: Data;Laikas;Lyga;Šeimininkai;Svečiai;Rezultatas;Trumpai1;Trumpai2
Data ir laikas – Lietuvos (Europe/Vilnius). Rezultatas – reguliaraus laiko (be pratęsimo ir 11 m.).
Failas perrašomas kiekvieną kartą (paskutinių DAYS dienų sužaistos rungtynės).
"""
import csv, json, os, sys, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Vilnius")
OUT = "results.csv"
KEY = (os.environ.get("FOOTBALL_DATA_KEY") or "").strip()


def get(url):
    req = urllib.request.Request(url, headers={"X-Auth-Token": KEY})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")


def regular_score(sc):
    rt = sc.get("regularTime") or {}
    ft = sc.get("fullTime") or {}
    s = rt if (sc.get("duration") in ("EXTRA_TIME", "PENALTY_SHOOTOUT") and rt.get("home") is not None) else ft
    if s.get("home") is None or s.get("away") is None:
        return None
    return f"{s['home']}:{s['away']}"


def main():
    if not KEY:
        print("FOOTBALL_DATA_KEY nenurodytas – praleidžiama.")
        return 0
    days = int(os.environ.get("DAYS") or 3)
    today = datetime.now(timezone.utc).date()
    # +1 diena, nes API dateTo neįtraukiamas
    url = ("https://api.football-data.org/v4/matches?status=FINISHED&dateFrom=%s&dateTo=%s"
           % (today - timedelta(days=days), today + timedelta(days=1)))
    data = get(url)
    rows = []
    for m in data.get("matches", []):
        res = regular_score(m.get("score") or {})
        if not res:
            continue
        dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")).astimezone(TZ)
        h, a = m["homeTeam"], m["awayTeam"]
        rows.append([dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M"),
                     (m.get("competition") or {}).get("name", ""),
                     h.get("name", ""), a.get("name", ""), res,
                     h.get("shortName") or h.get("name", ""), a.get("shortName") or a.get("name", "")])
    rows.sort()
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Data", "Laikas", "Lyga", "Šeimininkai", "Svečiai", "Rezultatas", "Trumpai1", "Trumpai2"])
        w.writerows(rows)
    print(f"Įrašyta rezultatų: {len(rows)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("Klaida:", e)
        sys.exit(1)
