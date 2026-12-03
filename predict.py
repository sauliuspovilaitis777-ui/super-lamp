#!/usr/bin/env python3
"""Surenka AI prognozes sporto rungtynėms ir įrašo jas į predictions.csv
(formatas tinka puslapio skilčiai „Duomenys → Importas“).

Kiekviena rungtynė užklausiama tik kartą kiekvienam AI ir tik prieš pradžią,
kad prognozė būtų tikra, o ne „po fakto“.

Reikalingi kintamieji (neprivalomi tiekėjai praleidžiami, jei nėra rakto):
  OPENAI_API_KEY,   OPENAI_MODEL
  ANTHROPIC_API_KEY, ANTHROPIC_MODEL
  GEMINI_API_KEY,   GEMINI_MODEL
Kiti:
  ASK_HOUR (numatyta 10) – nuo kelintos valandos (Lietuvos laiku) klausiama
  FORCE_ASK=1 – klausti nepaisant valandos (rankiniam paleidimui)
  DRY_RUN=1 – nekviečia API, įrašo bandomąją prognozę 1:0
Klausiama TIK šiandienos rungtynių, kurios dar neprasidėjo.
"""
import csv, json, os, re, sys, urllib.request, urllib.error
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Vilnius")
FIXTURES, PREDS, LOG = "fixtures.csv", "predictions.csv", "predictions_log.csv"
PROMPT = (
    "Prognozuok šių sporto rungtynių rezultatą.\n"
    "Varžybos: {league}\nData: {date}\n{home} (šeimininkai) – {away} (svečiai)\n"
    "Tai pramoginis prognozių žaidimas, tikslumo niekas nereikalauja. "
    "Visada duok vieną konkretų tikėtiniausią rezultatą, remdamasis komandų forma ir žiniomis; "
    "neatsisakyk ir nerašyk jokių paaiškinimų.\n"
    "Atsakyk TIK vienu JSON objektu, pavyzdžiui: "
    '{{"rezultatas": "2:1"}} (šeimininkų įvarčiai pirmi).'
)


def post(url, body, headers):
    req = urllib.request.Request(url, json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")


def ask_openai(prompt, key, model):
    d = post("https://api.openai.com/v1/chat/completions",
             {"model": model, "messages": [{"role": "user", "content": prompt}]},
             {"Authorization": "Bearer " + key})
    return d["choices"][0]["message"]["content"]


def ask_anthropic(prompt, key, model):
    d = post("https://api.anthropic.com/v1/messages",
             {"model": model, "max_tokens": 200,
              "messages": [{"role": "user", "content": prompt}]},
             {"x-api-key": key, "anthropic-version": "2023-06-01"})
    return d["content"][0]["text"]


def ask_gemini(prompt, key, model):
    d = post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
             {"contents": [{"parts": [{"text": prompt}]}]},
             {"x-goog-api-key": key})
    return d["candidates"][0]["content"]["parts"][0]["text"]


def ask_perplexity(prompt, key, model):
    # Perplexity Agent API (Sonar Chat Completions pakeitėjas)
    d = post("https://api.perplexity.ai/v1/agent",
             {"model": model, "input": prompt},
             {"Authorization": "Bearer " + key})
    if isinstance(d.get("output_text"), str) and d["output_text"].strip():
        return d["output_text"]
    parts = []
    for item in d.get("output", []):
        if item.get("type") == "message":
            for c in item.get("content", []):
                if c.get("type") == "output_text":
                    parts.append(c.get("text", ""))
    if not parts:
        raise KeyError("output_text")
    return "\n".join(parts)
  
def ask_grok(prompt, key, model):
    base = os.environ.get("XAI_BASE_URL") or "https://api.x.ai/v1"
    d = post(base.rstrip("/") + "/chat/completions",
             {"model": model, "messages": [{"role": "user", "content": prompt}]},
             {"Authorization": "Bearer " + key})
    return d["choices"][0]["message"]["content"]

PROVIDERS = {  # rodomas pavadinimas -> (funkcija, rakto kintamasis, modelio kintamasis)
    "ChatGPT": (ask_openai, "OPENAI_API_KEY", "OPENAI_MODEL"),
    "Claude": (ask_anthropic, "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"),
    "Gemini": (ask_gemini, "GEMINI_API_KEY", "GEMINI_MODEL"),
  "Perplexity": (ask_perplexity, "PERPLEXITY_API_KEY", "PERPLEXITY_MODEL"),
    "Grok": (ask_grok, "XAI_API_KEY", "XAI_MODEL"),
}


def parse_score(text):
    """Grąžina 'H:A' arba None, jei atsakymas netinkamas."""
    cand = text
    m = re.search(r"\{.*?\}", text, re.S)
    if m:
        try:
            cand = str(json.loads(m.group(0)).get("rezultatas", ""))
        except ValueError:
            pass
    m = re.fullmatch(r"\s*(\d{1,2})\s*[:\-–]\s*(\d{1,2})\s*", cand)
    if not m:
        m = re.search(r"(\d{1,2})\s*:\s*(\d{1,2})", text)
    return f"{int(m.group(1))}:{int(m.group(2))}" if m else None


def kickoff(row):
    t = (row.get("Laikas") or "00:00").strip() or "00:00"
    return datetime.fromisoformat(f"{row['Data'].strip()}T{t}").replace(tzinfo=TZ)


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def main():
    now = datetime.now(TZ)
    dry = os.environ.get("DRY_RUN") == "1"
    ask_hour = int(os.environ.get("ASK_HOUR", "10"))
    if now.hour < ask_hour and not dry and os.environ.get("FORCE_ASK") != "1":
        print(f"Dar nelaikas: klausiama nuo {ask_hour}:00 (Lietuvos laiku), dabar {now:%H:%M}.")
        return
    active = {}
    for name, (fn, kvar, mvar) in PROVIDERS.items():
        key, model = (os.environ.get(kvar) or "").strip(), (os.environ.get(mvar) or "").strip()
        if dry or (key and model):
            active[name] = (fn, key, model)
        elif key and not model:
            print(f"! {name}: nenurodytas {mvar}, praleidžiama", file=sys.stderr)
    if not active:
        sys.exit("Nėra nė vieno AI su raktu ir modeliu.")

    fixtures = read(FIXTURES)
    existing = {(r["Data"], r["Šeimininkai"], r["Svečiai"]): r for r in read(PREDS)}
    ais = list(PROVIDERS)  # fiksuota stulpelių tvarka
    log_new = []
    for fx in fixtures:
        key = (fx["Data"].strip(), fx["Šeimininkai"].strip(), fx["Svečiai"].strip())
        ko = kickoff(fx)
        if not (ko.date() == now.date() and now < ko):
            continue  # klausiame tik šiandienos rungtynių, kurios dar neprasidėjo
        row = existing.setdefault(key, {"Data": key[0], "Šeimininkai": key[1],
                                        "Svečiai": key[2], "Rezultatas": ""})
        for name, (fn, k, model) in active.items():
            if row.get(name):
                continue  # jau yra – neperrašome
            prompt = PROMPT.format(league=fx.get("Lyga", ""), date=ko.strftime("%Y-%m-%d %H:%M"),
                                   home=key[1], away=key[2])
            try:
                raw = "1:0" if dry else fn(prompt, k, model)
            except Exception as e:
                print(f"! {name} / {key}: {e}", file=sys.stderr)
                continue
            sc = parse_score(raw)
            if not sc:
                print(f"! {name} / {key}: netinkamas atsakymas: {raw[:80]!r}", file=sys.stderr)
                continue
            row[name] = sc
            log_new.append([now.isoformat(timespec="seconds"), *key, name, model or "dry", sc])
            print(f"{name}: {key[1]} – {key[2]} => {sc}")

    cols = ["Data", "Šeimininkai", "Svečiai", "Rezultatas", *ais]
    with open(PREDS, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols, delimiter=";", extrasaction="ignore", restval="")
        w.writeheader()
        for k in sorted(existing):
            w.writerow(existing[k])
    if log_new:
        new = not os.path.exists(LOG)
        with open(LOG, "a", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter=";")
            if new:
                w.writerow(["Užklausta", "Data", "Šeimininkai", "Svečiai", "AI", "Modelis", "Prognozė"])
            w.writerows(log_new)


if __name__ == "__main__":
    main()
