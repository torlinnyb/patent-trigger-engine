"""Run the whole flow: python run.py"""
import argparse
import csv
import json
import re
from datetime import date, timedelta
from pathlib import Path

from engine.accounts import contact_for, load_contacts, opponents, pick_accounts
from engine.client import BudgetExhausted, Client, load_token
from engine import report
from engine.profiles import load_profiles, size_fact
from engine.pipeline import ACCUSED, build_leads, dedupe, make_case, may_be_person, read_complaint, score, select_top

STATE = Path("cache/run_state.json")
SEARCH = {"type": "r", "nature_of_suit": "830", "order_by": "dateFiled desc"}


def load_companies():
    with open("companies.csv", newline="", encoding="utf-8") as handle:
        return [{**row, "aliases": row["aliases"].split(";")} for row in csv.DictReader(handle)]


def load_facts():
    facts = {}
    if Path("company_facts.csv").exists():
        with open("company_facts.csv", newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                if not row["source_url"].startswith("https://"):
                    raise SystemExit(f"Fact without source: {row}")
                facts.setdefault(row["company"], {})[row["fact"]] = row
    return facts


def load_opponents():
    """Opponents that a source shows to be operating companies, not just patent owners."""
    with open("opponents.csv", newline="", encoding="utf-8") as handle:
        return {row["opponent"]: row for row in csv.DictReader(handle)}


def run_date(requested):
    """An interrupted run keeps its date, so its cached queries stay valid."""
    if requested:
        return requested
    return json.loads(STATE.read_text())["as_of"] if STATE.exists() else date.today().isoformat()


def fetch_cases(client, companies, config, as_of):
    since = lambda days: (date.fromisoformat(as_of) - timedelta(days=days)).isoformat()
    aliases = [a for c in companies if c["search_12_months"] == "yes" for a in c["aliases"]]
    size, raw = config["aliases_per_query"], []
    for i in range(0, len(aliases), size):
        names = " OR ".join(f'"{a}"' for a in aliases[i:i + size])
        found = list(client.pages("search/", {
            **SEARCH, "q": f"party:({names}) AND dateFiled:[{since(config['lookback_days_watchlist'])} TO {as_of}]"}))
        print(f"watchlist {i // size + 1}: {len(found)} cases", flush=True)
        raw += found
    sweep = list(client.pages("search/", {
        **SEARCH, "q": f"dateFiled:[{since(config['lookback_days_sweep'])} TO {as_of}]"}))
    print(f"30-day sweep: {len(sweep)} cases", flush=True)
    return dedupe([make_case(r) for r in raw + sweep if (r["suitNature"] or "").startswith("830")])


def fetch_registry(client, docket_id):
    return [{"name": p["name"], "roles": [t["name"] for t in p["party_types"]]}
            for p in client.pages("parties/", {"docket": docket_id})]


def fetch_each(client, docket_ids, fetch, what):
    """Fetch per docket. Out of quota: cached dockets still load, the rest are reported and left out."""
    found, skipped = {}, 0
    for docket_id in docket_ids:
        try:
            found[docket_id] = fetch(client, docket_id)
        except BudgetExhausted:
            skipped += 1
    if skipped:
        print(f"API quota used up: {skipped} {what} not fetched. Run again later to add them.", flush=True)
    return found, skipped


def fetch_complaint(client, docket_id):
    return read_complaint(client.get("docket-entries/", {"docket": docket_id, "entry_number": 1})["results"])


def rank(cases, companies, registries, config, facts, as_of, complaints=None, opponents=()):
    leads = [score(l, facts, config, as_of, complaints, opponents) for l in build_leads(cases, companies, registries, config)]
    return sorted(leads, key=lambda l: (bool(l["excluded_reason"]), -l["total"], l["company"]))


def safe_cell(value):
    """External text must not run as a formula in a spreadsheet. A phone number like +46 8 123 is fine."""
    risky = isinstance(value, str) and value[:1] and value[:1] in "=+-@" and not re.fullmatch(r"\+[\d ()-]+", value)
    return f"'{value}" if risky else value


def write_csv(leads, facts):
    Path("output").mkdir(exist_ok=True)
    with open("output/all_leads.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        parts = list(leads[0]["scores"])
        writer.writerow(["rank", "company", "country", "region", "trigger_type", "total", *parts, "dispute_count",
                         "stakes_case_url", "complaint_pages", "patents_asserted", "newest_case", "docket_number", "court", "date_filed", "party_names", "role_source",
                         "flags", "excluded_reason", "source_url", "other_cases", "fact_sources"])
        for i, lead in enumerate(leads, 1):
            if may_be_person(lead):
                continue  # no private individuals in the file
            main, *rest = lead["events"]
            case = main["case"]
            row = [i, lead["company"], lead["country"], lead["region"], lead["trigger_type"], lead["total"],
                   *lead["scores"].values(), lead["dispute_count"], lead["key_event"]["case"]["url"],
                   lead["complaint"]["pages"] if lead["complaint"] else "not read",
                   len(lead["complaint"]["patents"]) if lead["complaint"] else "not read", case["case_name"], case["docket_number"],
                   case["court_id"], case["date_filed"], "; ".join(main["parties"]), main["role_source"],
                   "; ".join(lead["flags"]), lead["excluded_reason"], case["url"],
                   "; ".join(e["case"]["url"] for e in rest),
                   "; ".join(f["source_url"] for f in facts.get(lead["company"], {}).values())]
            writer.writerow([safe_cell(v) for v in row])


def write_accounts(accounts, top, briefs, facts, contacts, profiles):
    fields = ("name", "title", "person_source", "phone", "phone_label", "phone_source", "email", "email_label", "email_source", "note")
    with open("output/accounts.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rank", "top10", "score", "company", "country", "region", "about", "industry", "headquarters", "employees", "website",
                         *(f"contact_{f}" for f in fields), "case_name", "docket_number", "court", "date_filed", "judge", "cause", "other_side",
                         "law_firms", "patents", "complaint_pages", "case_url", "email_subject", "email_body"])
        for i, lead in enumerate(accounts, 1):
            contact, profile = contact_for(lead["company"], contacts, profiles), profiles.get(lead["company"], {})
            case, complaint = lead["key_event"]["case"], lead["complaint"]
            subject, *body = report.email_for(lead, report.current(lead, briefs), contact)
            row = [i, "yes" if i <= len(top) else "", lead["total"], lead["company"], lead["country"], lead["region"],
                   *(profile.get(k) for k in ("about", "industry", "headquarters")),
                   facts.get(lead["company"], {}).get("size", {}).get("value"), profile.get("website"), *(contact.get(f) for f in fields),
                   case["case_name"], case["docket_number"], case["court"], case["date_filed"], case["judge"], case["cause"],
                   "; ".join(opponents(lead)), "; ".join(case["firms"]), "; ".join(complaint["patents"]) if complaint else "not read",
                   complaint["pages"] if complaint else "not read", case["url"], subject.removeprefix("Subject: "), "\n\n".join(body)]
            writer.writerow([safe_cell("unknown" if v in (None, "") and n != 1 else v) for n, v in enumerate(row)])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", help="run date, YYYY-MM-DD (default: today)")
    args = parser.parse_args()
    config = json.loads(Path("config.json").read_text())
    companies, facts = load_companies(), load_facts()
    client, as_of = Client(load_token()), run_date(args.as_of)
    profiles = load_profiles(companies)
    for company, profile in profiles.items():
        if size_fact(profile):
            facts.setdefault(company, {}).setdefault("size", size_fact(profile))
    STATE.write_text(json.dumps({"as_of": as_of}))
    try:
        cases = fetch_cases(client, companies, config, as_of)
    except BudgetExhausted as stop:
        raise SystemExit(f"{stop} Progress is saved in cache/.")
    print(f"{len(cases)} unique cases")
    registries, tried, missing = {}, set(), 0
    # Verifying roles can reorder the list, so repeat until the whole shortlist is verified.
    while True:
        leads = rank(cases, companies, registries, config, facts, as_of)
        # Sorted by score alone: an unverified role must not hide a company behind weaker leads.
        top = [l for l in sorted(leads, key=lambda l: -l["total"])
               if l["excluded_reason"] in ("", "role unclear, needs manual check")
               and l["region_source"] == "watchlist"][:config["verify_top"]]
        top += leads[:config["verify_top"]]
        todo = {e["case"]["docket_id"] for l in top for e in l["events"][:4]} - tried
        if not todo:
            break
        print(f"verifying roles in {len(todo)} cases", flush=True)
        found, skipped = fetch_each(client, sorted(todo), fetch_registry, "party lists")
        registries.update(found)
        tried |= todo
        missing += skipped
    to_read = [e["case"]["docket_id"] for l in [l for l in leads if not l["excluded_reason"]][:config["read_complaints_top"]]
               for e in [e for e in l["events"] if e["trigger"] in ACCUSED][:3]]
    complaints, skipped = fetch_each(client, dict.fromkeys(to_read), fetch_complaint, "complaints")
    missing += skipped
    print(f"{sum(c is not None for c in complaints.values())} complaints read", flush=True)
    leads = rank(cases, companies, registries, config, facts, as_of, complaints, load_opponents())
    top = select_top(leads, config)
    write_csv(leads, facts)
    briefs, notes = (json.loads(Path(f).read_text(encoding="utf-8")) for f in ("briefs.json", "notes.json"))
    contacts, accounts = load_contacts(), pick_accounts(leads, top, config["accounts"])
    year = {c["company"] for c in companies if c["search_12_months"] == "yes"}
    for lead in accounts:
        lead["searched_year"] = lead["company"] in year
    Path("output/top10.html").write_text(
        report.render(accounts, len(top), briefs, facts, contacts, profiles, config, as_of, len(cases), notes), encoding="utf-8")
    write_accounts(accounts, top, briefs, facts, contacts, profiles)
    if not missing:
        STATE.unlink()  # otherwise the next run finishes this date first
    kept = sum(not may_be_person(l) for l in leads)
    print(f"{kept} leads written to output/all_leads.csv, {len(accounts)} accounts to output/top10.html and output/accounts.csv")
    lacking = [l["company"] for l in accounts if not contact_for(l["company"], contacts, profiles).get("name")]
    print(f"{len(lacking)} accounts without a named contact, add them to contacts.csv: {', '.join(lacking)}")
    for i, lead in enumerate(leads[:25], 1):
        case = lead["key_event"]["case"]
        print(f"{'*' if lead in top else ' '}{i:2} {lead['total']:5} {lead['company'][:24]:24} {lead['region']:7} "
              f"stakes {lead['stakes_share']:<4} {case['date_filed']} {case['case_name'][:60]}")


if __name__ == "__main__":
    main()
