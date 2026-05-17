#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Daglig sync: e-conomic YTD-omsætning → Pipedrive deal stages.

Kør med READ_ONLY=true for at se hvad der VILLE blive ændret.
Sæt READ_ONLY=false for at aktivere faktiske Pipedrive-opdateringer.
"""
import os
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass
import time
import datetime
import difflib
import logging
import requests

# ── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    stream=sys.stdout,
)
log = logging.getLogger(__name__)

# ── Stage-klassificering ──────────────────────────────────────────────────────

def classify_revenue(amount: float) -> str:
    if amount <= 0:
        return "Ingen omsætning"
    elif amount < 20_000:
        return "<20"
    elif amount < 50_000:
        return "<50"
    elif amount < 150_000:
        return "<150"
    else:
        return "150+"

# ── Kendte kundernumre (fra fill_reseller_desktop.py) ────────────────────────

CUST_MAP = {
    "Sortimo":               "982759976",
    "Worksystem Sverige":    "63644001",
    "BOTT":                  "982760194",
    "Modul":                 "982759967",
    "Midtjysk":              "982759897",
    "PM Bilinventar":        "982759974",
    "AO":                    "982760050",
    "RTT":                   "982759906",
    "Proff":                 "982760045",
    "VanKompagniet":         "982759902",
    "Sv. Søger":             "23292735",
    "PJ Handel":             "982760067",
    "NOWAS":                 "982759903",
    "ThermoFlex":            "982760002",
    "Danlad":                "34563675",
    "Haarby":                "982760065",
    "SK Montering":          "982760073",
    "Langhøj":               "982760077",
    "TJ Karosseri":          "982760158",
    "Håndværker butikken":   "89435624",
    "Lemvigh Müller":        "982759900",
    "SOCCO":                 "982759911",
    "AutoG Aalborg":         "982759989",
    "Eco2Clean":             "982760043",
    "Carl Ras":              "982760048",
    "Muheco":                "982760084",
    "Ahlsell":               "982760160",
    "AC Rusty":              "982760185",
    "Lotek":                 "982760220",
    "SVS værktøj":           "982760222",
}

SEARCH_ALIASES = {
    "Lemvigh Müller":          "Lemvigh",
    "Sv. Søger":               "Søger",
    "Dansk Montage & Sikring": "Dansk Montage",
    "VanKompagniet":           "VanKompagniet",
    "Semler Fleet":            "Semler",
    "PM Bilinventar":          "PM Bilinventar",
}

# ── Config ───────────────────────────────────────────────────────────────────

def load_config() -> dict:
    missing = []
    cfg = {}
    for key in ("E_CONOMIC_APP_SECRET", "E_CONOMIC_AGREEMENT_TOKEN", "PIPEDRIVE_TOKEN"):
        val = os.environ.get(key, "").strip()
        if not val:
            missing.append(key)
        cfg[key] = val
    if missing:
        log.error("Manglende environment variables: %s", ", ".join(missing))
        log.error("Se .env.example for vejledning.")
        sys.exit(1)
    cfg["READ_ONLY"] = os.environ.get("READ_ONLY", "true").strip().lower() != "false"
    return cfg

# ── e-conomic API ─────────────────────────────────────────────────────────────

ECONOMIC_BASE = "https://restapi.e-conomic.com"

def economic_get(url: str, cfg: dict) -> dict:
    headers = {
        "X-AppSecretToken":      cfg["E_CONOMIC_APP_SECRET"],
        "X-AgreementGrantToken": cfg["E_CONOMIC_AGREEMENT_TOKEN"],
        "Content-Type":          "application/json",
    }
    for attempt in range(3):
        r = requests.get(url, headers=headers, timeout=20)
        if r.status_code == 429:
            wait = int(r.headers.get("Retry-After", 5))
            log.warning("e-conomic rate limit — venter %ds", wait)
            time.sleep(wait)
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"e-conomic API fejlede efter 3 forsøg: {url}")


def get_ytd_revenue(cust_no: str, cfg: dict) -> float:
    today = datetime.date.today()
    year = today.year
    flt = (
        f"customer.customerNumber%24eq%3A{cust_no}"
        f"%24and%3Adate%24gte%3A{year}-01-01"
        f"%24and%3Adate%24lte%3A{today.isoformat()}"
    )
    page_url = f"{ECONOMIC_BASE}/invoices/booked?filter={flt}&pagesize=1000"
    total = 0.0
    while page_url:
        d = economic_get(page_url, cfg)
        for inv in d.get("collection", []):
            total += inv.get("netAmountInBaseCurrency", 0)
        page_url = d.get("pagination", {}).get("nextPage")
        if page_url:
            time.sleep(0.1)
    return total


def build_revenue_map(cfg: dict) -> dict:
    """Returnerer {display_name: ytd_amount} for alle kendte kunder."""
    revenue = {}
    names = list(CUST_MAP.keys())
    log.info("Henter YTD-omsætning fra e-conomic for %d kunder ...", len(names))
    for name in names:
        cust_no = CUST_MAP[name]
        try:
            amount = get_ytd_revenue(cust_no, cfg)
            revenue[name] = amount
            log.info("  %-30s %s kr", name, _fmt_kr(amount))
        except Exception as e:
            log.warning("  %-30s FEJL: %s", name, e)
            revenue[name] = 0.0
        time.sleep(0.15)
    return revenue

# ── Pipedrive API ─────────────────────────────────────────────────────────────

PD_BASE = "https://api.pipedrive.com/v1"

def pd_get(path: str, cfg: dict, params: dict | None = None) -> dict:
    p = params or {}
    p["api_token"] = cfg["PIPEDRIVE_TOKEN"]
    for attempt in range(3):
        r = requests.get(f"{PD_BASE}{path}", params=p, timeout=20)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 5)))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"Pipedrive GET fejlede: {path}")


def pd_patch(path: str, cfg: dict, body: dict) -> dict:
    params = {"api_token": cfg["PIPEDRIVE_TOKEN"]}
    r = requests.put(f"{PD_BASE}{path}", json=body, params=params, timeout=20)
    if not r.ok:
        log.error("Pipedrive PUT fejl %d: %s", r.status_code, r.text[:200])
    r.raise_for_status()
    return r.json()


def get_pipeline_id(cfg: dict) -> int:
    d = pd_get("/pipelines", cfg)
    log.info("Alle pipelines i kontoen:")
    for p in d.get("data") or []:
        log.info("  id=%-4s  %s", p["id"], p.get("name"))
        if p.get("name") == "DK resellers":
            found_id = p["id"]
    if "found_id" not in dir():
        raise RuntimeError("Pipedrive pipeline 'DK resellers' ikke fundet.")
    log.info("Bruger pipeline id=%s ('DK resellers')", found_id)
    return found_id


def get_stages(pipeline_id: int, cfg: dict) -> dict:
    """Returnerer {stage_name: stage_id}."""
    d = pd_get("/stages", cfg, {"pipeline_id": pipeline_id})
    stages = {}
    for s in d.get("data") or []:
        stages[s["name"]] = s["id"]
    log.info("Stages fundet i Pipedrive: %s", list(stages.keys()))
    return stages


def get_deals(pipeline_id: int, stage_ids: list, cfg: dict) -> list:
    """Henter deals via stage-endpoints — garanterer kun deals fra den korrekte pipeline."""
    deals = []
    for stage_id in stage_ids:
        start = 0
        while True:
            d = pd_get(f"/stages/{stage_id}/deals", cfg, {
                "start": start,
                "limit": 100,
            })
            batch = d.get("data") or []
            deals.extend(batch)
            pagination = (d.get("additional_data") or {}).get("pagination", {})
            if pagination.get("more_items_in_collection") and pagination.get("next_start") is not None:
                start = pagination["next_start"]
            else:
                break
    return deals

# ── Fuzzy matching ────────────────────────────────────────────────────────────

def match_org_to_revenue(org_name: str, revenue_map: dict) -> tuple[str | None, float, float]:
    """
    Returnerer (matched_key, revenue, score).
    Prøver direkte substring-match mod CUST_MAP-nøgler først,
    derefter difflib fuzzy match.
    """
    if not org_name:
        return None, 0.0, 0.0

    org_lower = org_name.lower()

    # Direkte match mod CUST_MAP-nøgler (substring begge veje)
    for key in revenue_map:
        if key.lower() in org_lower or org_lower in key.lower():
            return key, revenue_map[key], 1.0

    # Fuzzy match
    candidates = list(revenue_map.keys())
    matches = difflib.get_close_matches(
        org_lower,
        [c.lower() for c in candidates],
        n=1,
        cutoff=0.55,
    )
    if matches:
        matched_lower = matches[0]
        matched_key = candidates[[c.lower() for c in candidates].index(matched_lower)]
        score = difflib.SequenceMatcher(None, org_lower, matched_lower).ratio()
        return matched_key, revenue_map[matched_key], score

    # Prøv alias-baseret match
    for alias_display, alias_search in SEARCH_ALIASES.items():
        if alias_search.lower() in org_lower:
            if alias_display in revenue_map:
                return alias_display, revenue_map[alias_display], 0.8

    best_score = max(
        (difflib.SequenceMatcher(None, org_lower, c.lower()).ratio() for c in candidates),
        default=0.0,
    )
    return None, 0.0, best_score

# ── Formatering ───────────────────────────────────────────────────────────────

def _fmt_kr(amount: float) -> str:
    return f"{amount:,.0f}".replace(",", ".")

# ── Hoved-logik ───────────────────────────────────────────────────────────────

def main():
    cfg = load_config()
    mode_label = "READ_ONLY" if cfg["READ_ONLY"] else "LIVE"
    now = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    log.info("=" * 60)
    log.info("Pipedrive Revenue Sync — %s  [%s]", now, mode_label)
    log.info("=" * 60)

    # 1. Hent omsætning fra e-conomic
    revenue_map = build_revenue_map(cfg)

    # 2. Hent Pipedrive data
    log.info("\nHenter Pipedrive pipeline 'DK resellers' ...")
    pipeline_id = get_pipeline_id(cfg)
    stages = get_stages(pipeline_id, cfg)
    deals = get_deals(pipeline_id, list(stages.values()), cfg)
    log.info("Antal deals: %d\n", len(deals))

    # Valider at alle påkrævede stages eksisterer
    required = {"Ingen omsætning", "<20", "<50", "<150", "150+"}
    missing_stages = required - set(stages.keys())
    if missing_stages:
        log.error("FEJL: Følgende stages mangler i Pipedrive: %s", missing_stages)
        log.error("Opret dem manuelt i Pipedrive UI og kør igen.")
        sys.exit(1)

    # 3. Evaluer hvert deal
    moved = 0
    no_match = 0
    errors = 0

    log.info("%-40s  %-16s  %-16s  %s", "Deal/Org", "Nuværende stage", "Mål-stage", "Omsætning")
    log.info("-" * 90)

    for deal in deals:
        org_name = deal.get("org_name") or ""
        deal_title = deal.get("title", "(uden titel)")
        current_stage_id = deal.get("stage_id")
        deal_id = deal["id"]

        # Find nuværende stage-navn
        current_stage_name = next(
            (name for name, sid in stages.items() if sid == current_stage_id),
            f"ukendt (id={current_stage_id})",
        )

        display_name = org_name or deal_title

        # Match mod e-conomic
        matched_key, revenue, score = match_org_to_revenue(org_name, revenue_map)

        if matched_key is None:
            no_match += 1
            log.info(
                "[NOMATCH] %-36s  ingen match i e-conomic (bedste score: %.2f)",
                display_name[:36], score,
            )
            continue

        target_stage = classify_revenue(revenue)
        target_stage_id = stages.get(target_stage)

        if target_stage_id is None:
            errors += 1
            log.error("[ERROR]   %-36s  stage '%s' ikke fundet i Pipedrive", display_name[:36], target_stage)
            continue

        if current_stage_id == target_stage_id:
            log.info(
                "[INFO]    %-36s  uændret (%-14s)  %s kr",
                display_name[:36], target_stage, _fmt_kr(revenue),
            )
            continue

        # Deal skal flyttes
        moved += 1
        log.info(
            "[%s] %-36s  %-14s -> %-14s  %s kr",
            "MOVED   " if not cfg["READ_ONLY"] else "VILLE   ",
            display_name[:36],
            current_stage_name,
            target_stage,
            _fmt_kr(revenue),
        )

        if not cfg["READ_ONLY"]:
            try:
                pd_patch(f"/deals/{deal_id}", cfg, {"stage_id": target_stage_id})
                time.sleep(0.2)
            except Exception as e:
                errors += 1
                log.error("  → Pipedrive PATCH fejl: %s", e)

    # 4. Summary
    log.info("\n" + "=" * 60)
    log.info("Sync færdig %s  [%s]", now, mode_label)
    log.info("  Deals evalueret:       %d", len(deals))
    if cfg["READ_ONLY"]:
        log.info("  Deals der VILLE flyttes: %d  (ingen opdateringer foretaget)", moved)
    else:
        log.info("  Deals flyttet:         %d", moved)
    log.info("  Ingen match i e-conomic: %d", no_match)
    log.info("  Fejl:                  %d", errors)
    log.info("=" * 60)

    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
