"""Pure logic: party roles, company matching, de-duplication and scoring. No network."""
import re
import unicodedata
from datetime import date

ACCUSED = ("defendant", "declaratory_plaintiff")
SITE = "https://www.courtlistener.com"
_SPECIAL = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "ß": "ss", "đ": "d"})
_LEGAL = {"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company", "lp",
          "llp", "plc", "ab", "publ", "as", "asa", "aps", "oy", "oyj", "gmbh", "ag", "se", "sa", "sas",
          "spa", "srl", "bv", "nv", "kg", "kgaa", "the"}
_FORMS = [("nordic", r"\b(A/S|ApS|AB|Oy|Oyj|ASA)\b\.?"),
          ("europe", r"(?i:\b(GmbH|S\.p\.A|S\.r\.l|B\.V|N\.V|S\.A\.S|KGaA|plc)\b)|\bAG\b")]
_NOT_COMPANY = re.compile(r"schedule a\b|\bdoes?\b \d|john doe|partnerships and unincorporated|squires|"
                          r"united states|patent and trademark|individuals", re.I)


_COMPANY_WORD = re.compile(
    r"\b(foundation|university|group|technolog\w*|systems?|holdings?|bank|store|pharma\w*|electronics|usa|pbc|ulc|uab|sau|sl|sia|"
    r"wireless|gongsi|gong si)\b|gongsi$", re.I)


def may_be_person(lead):
    """An excluded party we do not know and whose name has no sign of being a company."""
    name = lead["events"][0]["parties"][0]
    return bool(lead["excluded_reason"]) and lead["region_source"] != "watchlist" and not (
        _COMPANY_WORD.search(name) or _LEGAL & set(norm(name).split()))


def norm(name):
    text = unicodedata.normalize("NFKD", (name or "").translate(_SPECIAL))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"(?<=\b\w)[./](?=\w\b)", "", text)          # A/S -> as, S.A. -> sa
    text = re.sub(r"['’.]", "", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def core(name):
    """Name without legal form, used as the grouping key."""
    words = norm(re.split(r"\b[dfa]/?[bk]/?a\b", name, flags=re.I)[0]).split()
    while len(words) > 1 and words[-1] in _LEGAL:
        words.pop()
    return " ".join(words[1:] if len(words) > 1 and words[0] == "the" else words)


def match_company(party, companies):
    """Watchlist company whose alias is a whole-word phrase in the party name (longest alias wins)."""
    hay, best = f" {norm(party)} ", (0, None)
    for company in companies:
        for alias in company["aliases"]:
            needle = norm(alias)
            if f" {needle} " in hay and len(needle) > best[0]:
                best = (len(needle), company)
    return best[1]


def region_from_legal_form(name):
    for region, pattern in _FORMS:
        if re.search(pattern, name):
            return region
    return "unknown"


def same(a, b):
    a, b = core(a), core(b)
    return bool(a and b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def make_case(raw):
    texts = [d.get("description") or "" for d in raw.get("recap_documents", [])]
    return {
        "docket_id": raw["docket_id"], "case_name": raw["caseName"], "docket_number": raw["docketNumber"],
        "court_id": raw["court_id"], "date_filed": raw["dateFiled"], "date_terminated": raw["dateTerminated"],
        "cause": raw["cause"] or "", "nature_of_suit": raw["suitNature"] or "",
        "parties": list(dict.fromkeys(raw.get("party") or [])), "url": SITE + raw["docket_absolute_url"],
        "court": court_name(raw["court"]), "court_short": raw["court_citation_string"], "judge": raw.get("assignedTo") or "",
        "jury": raw.get("juryDemand") or "", "firms": list(dict.fromkeys(raw.get("firm") or [])),
        "texts": texts, "flags": case_flags(texts),
    }


def court_name(name):
    """'District Court, D. Delaware' -> 'District of Delaware'"""
    found = re.fullmatch(r"District Court, ([NSEWCM]?)\.?D\. (.+)", name)
    sides = {"N": "Northern ", "S": "Southern ", "E": "Eastern ", "W": "Western ", "C": "Central ", "M": "Middle ", "": ""}
    return f"{sides[found[1]]}District of {found[2]}" if found else name


def case_flags(texts):
    joined = " ".join(texts)
    flags = []
    if re.search(r"\bsever(ed|ing)?\b", joined, re.I):
        flags.append("severed_from_older_case")
    if re.search(r"case transferred (in )?from|transferred from district|received .* from .* district", joined, re.I):
        flags.append("transferred_from_other_court")
    return flags


def dedupe(cases):
    """One entry per docket, and one per court + docket number (judge suffixes are ignored)."""
    seen_id, seen_number, out = set(), set(), []
    for case in cases:
        number = re.match(r"(?:\d+:)?(\d+-\w+-\d+)", case["docket_number"] or "")
        key = (case["court_id"], number.group(1) if number else case["docket_number"])
        if case["docket_id"] in seen_id or key in seen_number:
            continue
        seen_id.add(case["docket_id"])
        seen_number.add(key)
        out.append(case)
    return out


def _registry_role(names):
    roles = {n.lower() for n in names}
    plaintiff = any(r.startswith("plaintiff") for r in roles)
    defendant = any(r.startswith("defendant") for r in roles)
    counter = any("counter" in r for r in roles)
    if plaintiff and defendant:
        return "unclear"
    if plaintiff or defendant:
        return "plaintiff" if plaintiff else "defendant"
    return "unclear" if counter or not roles else "other"


def resolve_role(case, party, registry=None):
    """Return (role, source). Sources that disagree give 'unclear', never a guess."""
    if registry:
        names = [t for p in registry if norm(p["name"]) == norm(party) for t in p["roles"]]
        if names:
            return _registry_role(names), "party_registry"
    votes = {}
    for text in case["texts"]:
        found = re.search(r"\bcomplaint\b.*?\bagainst (.+?)(?:\(\s*filing fee|, filed by|\bfiled by|\. ?\()", text, re.I | re.S)
        filed = re.search(r"\bcomplaint\b.*?\bfiled by (.+?)(?:\. ?\(|\(attach|$)", text, re.I | re.S)
        for hit, role in ((found, "defendant"), (filed, "plaintiff")):
            if hit and core(party) and f" {core(party)} " in f" {norm(hit.group(1))} ":
                votes.setdefault(role, "complaint_text")
    sides = re.split(r"\s+vs?\.\s+", case["case_name"], maxsplit=1)
    if len(sides) == 2:
        left, right = same(party, sides[0]), same(party, sides[1])
        if left != right:
            votes.setdefault("plaintiff" if left else "defendant", "case_name")
    if len(votes) == 1:
        return next(iter(votes.items()))
    return "unclear", "conflict" if votes else "no_source"


def read_complaint(entries):
    """Facts from docket entry 1, or None if it is missing or not a complaint."""
    for entry in entries:
        for doc in entry["recap_documents"]:
            text = doc.get("plain_text") or ""
            if doc.get("attachment_number") or not text or "COMPLAINT" not in ((entry.get("description") or "")[:60] + text[:3000]).upper():
                continue
            numbers = list(dict.fromkeys(re.findall(r"\b(?:1[0-3]|[5-9]),\d{3},\d{3}\b", re.sub(r"\$ ?[\d,]+", "", text))))
            # Complaints give asserted patents a short name (the '118 patent). Background citations have none.
            named = [n for n in numbers if len(re.findall(rf"[^\w\s,.]\s?{n[-3:]}\b", text)) >= 2
                     or text.count(n) >= 3]
            numbers = named or numbers[:1]
            return {"pages": doc["page_count"] or 0, "patents": numbers,
                    "url": SITE + doc["absolute_url"]}
    return None


def stakes(event, complaint, opponents, config):
    """How serious one dispute is (0-1). Unread complaints score 0 and are flagged, never estimated."""
    rules = config["stakes_share"]
    committed = event["trigger"] == "declaratory_plaintiff" or any(
        f" {norm(o)} " in f" {norm(key)} " for o in opponents for key in event["opponents"])
    share = rules["committed_opponent"] * committed
    if complaint:
        share += rules["patents"].get(str(min(len(complaint["patents"]), 3)), 0)
        share += max(v for k, v in rules["pages"].items() if complaint["pages"] >= int(k))
    return round(share, 2)


def is_appeal(case):
    return bool(re.fullmatch(r"ca\d+|cadc|cafc|scotus", case["court_id"]))


def is_declaratory(case):
    return "2201" in case["cause"] or "declarat" in case["cause"].lower()


def build_leads(cases, companies, registries, config):
    leads = {}
    for case in cases:
        registry = registries.get(case["docket_id"])
        per_company = {}
        for party in case["parties"]:
            company = match_company(party, companies)
            role, source = resolve_role(case, party, registry)
            key = company["company"] if company else core(party)
            if key and not _NOT_COMPANY.search(party):
                entry = per_company.setdefault(key, {"company": company, "parties": [], "roles": {}})
                entry["parties"].append(party)
                entry["roles"].setdefault(role, source)
        plaintiffs = [k for k, e in per_company.items() if "plaintiff" in e["roles"]]
        for key, entry in per_company.items():
            roles = set(entry["roles"]) - {"other"}
            known = roles - {"unclear"}
            if known == {"defendant"} and is_declaratory(case):
                trigger, role = "declaratory_defendant", "defendant"   # owns the patent, is not accused
            elif known == {"defendant"}:
                trigger, role = "defendant", "defendant"
            elif known == {"plaintiff"} and is_declaratory(case):
                trigger, role = "declaratory_plaintiff", "plaintiff"
            elif known == {"plaintiff"} or not roles:
                continue                                     # enforcing its own patents: not a lead
            else:
                trigger, role = "unclear_role", "unclear"
            company = entry["company"]
            lead = leads.setdefault(key, {
                "company": key if company else entry["parties"][0],
                "country": company["country"] if company else "unknown",
                "region": company["region"] if company else region_from_legal_form(entry["parties"][0]),
                "region_source": "watchlist" if company else "legal_form", "events": []})
            lead["events"].append({
                "case": case, "trigger": "appeal" if is_appeal(case) else trigger, "parties": entry["parties"],
                "role_source": entry["roles"].get(role, "conflict"),
                "opponents": [k for k in plaintiffs if k != key] if trigger != "declaratory_plaintiff"
                else [k for k, e in per_company.items() if "defendant" in e["roles"]]})
    for lead in leads.values():
        lead["events"].sort(key=lambda e: (e["trigger"] in ACCUSED, e["trigger"] == "unclear_role",
                                           e["case"]["date_filed"]), reverse=True)
        main = lead["events"][0]
        lead["trigger_type"] = main["trigger"]
        lead["flags"] = list(main["case"]["flags"])
        if main["trigger"] == "unclear_role":
            lead["flags"].append("defendant_unclear")
        if lead["region_source"] == "legal_form":
            lead["flags"].append("region_inferred_from_legal_form" if lead["region"] != "unknown" else "region_unknown")
        lead["excluded_reason"] = exclusion(lead, config)
    return list(leads.values())


def exclusion(lead, config):
    names = [lead["company"], *lead["events"][0]["parties"]]
    for label, group in (("existing Stilta customer", "existing_customers"),
                         ("patent assertion entity", "patent_assertion_entities")):
        if any(f" {norm(x)} " in f" {norm(n)} " for x in config[group] for n in names):
            return label
    return {"unclear_role": "role unclear, needs manual check",
            "declaratory_defendant": "patent owner in a declaratory action, not accused",
            "appeal": "appeal only, no new complaint"}.get(lead["trigger_type"], "")


def disputes(lead):
    """Distinct opponents. Several cases by one plaintiff are one dispute."""
    return len({tuple(sorted(e["opponents"])) or e["case"]["docket_id"]
                for e in lead["events"] if e["trigger"] in ACCUSED})


def score(lead, facts, config, as_of, complaints=None, opponents=()):
    complaints = complaints or {}
    weights, main = config["weights"], lead["events"][0]
    age = (date.fromisoformat(as_of) - date.fromisoformat(main["case"]["date_filed"])).days
    fact = facts.get(lead["company"], {})
    tier = lambda name: config["tier_share"][fact.get(name, {}).get("tier", "unknown")]
    count = disputes(lead)
    fit = config["fit_share"]
    rated = [(stakes(e, complaints.get(e["case"]["docket_id"]), opponents, config), e)
             for e in lead["events"] if e["trigger"] in ACCUSED and not e["case"]["date_terminated"]]   # a closed case is no reason to call
    lead["stakes_share"], lead["key_event"] = max(rated, key=lambda r: r[0], default=(0, main))
    lead["complaint"] = complaints.get(lead["key_event"]["case"]["docket_id"])
    share = {
        "stakes": lead["stakes_share"],
        "freshness": max(0.0, 1 - age / config["lookback_days_watchlist"]),
        "region": config["region_share"][lead["region"]],
        "size_patents": (tier("size") + tier("patents")) / 2,
        "repeat": config["repeat_share"].get(str(min(count, 4)), 0),
        "fit": (fit["accused_or_declaratory"] * (main["trigger"] in ACCUSED)
                + fit["case_open"] * (not main["case"]["date_terminated"])
                + fit["early_stage"] * (age <= config["early_stage_days"])),
        "in_house_ip": tier("in_house_ip"),
    }
    lead["scores"] = {k: round(weights[k] * v, 1) for k, v in share.items()}
    lead["total"] = round(sum(lead["scores"].values()), 1)
    lead["dispute_count"] = count
    return lead


def select_top(leads, config):
    """Best leads within the regional limits. Weak disputes are left out even if the list gets shorter."""
    rules, picked, regions, dockets = config["top_list"], [], {}, set()
    for lead in leads:
        docket = lead["key_event"]["case"]["docket_id"]
        room = rules["max_per_region"].get(lead["region"], 0) - regions.get(lead["region"], 0)
        if lead["excluded_reason"] or lead["key_event"]["case"]["date_terminated"] or lead["stakes_share"] < rules["min_stakes_share"] or room <= 0 or docket in dockets:
            continue
        picked.append(lead)
        dockets.add(docket)
        regions[lead["region"]] = regions.get(lead["region"], 0) + 1
        if len(picked) == rules["size"]:
            break
    return picked
