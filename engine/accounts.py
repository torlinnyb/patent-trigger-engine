"""Turns ranked leads into accounts: who to contact, what the case is about and a first email."""
import csv
import re
from datetime import date

from engine.pipeline import ACCUSED, _COMPANY_WORD, _LEGAL, norm, same

SOURCED = (("name", "person_source"), ("phone", "phone_source"), ("email", "email_source"))
AGENTS = ("Stilta's agents search patents, papers and archived product pages for prior art, "
          "and link every finding to its source so your team can check it.")
PHARMA = ("Stilta's agents search scientific papers and regulatory records alongside patents, "
          "and link every finding to its source so your team can check it.")
ASK = "Would you pick one claim as a test, and tell us up front what a useful result would have to show?"


def load_contacts(path="contacts.csv"):
    """A name, phone or email without a source link stops the run."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="|"))
    for row in rows:
        for value, source in SOURCED:
            if row[value] and not row[source].startswith("https://"):
                raise SystemExit(f"{row['company']}: {value} has no source")
    return {row["company"]: row for row in rows}


def contact_for(company, contacts, profiles):
    """The researched contact. The company number from Wikidata or the SEC fills in for a missing phone."""
    row, profile = dict(contacts.get(company, {})), profiles.get(company, {})
    if not row.get("phone") and profile.get("phone"):
        sec = "sec.gov" in profile["phone_source"]
        row.update(phone=profile["phone"], phone_source=profile["phone_source"],
                   phone_label="Company number, SEC filing" if sec else "Company number, Wikidata")
    return row


def is_company(name):
    return bool(_COMPANY_WORD.search(name) or _LEGAL & set(norm(name).split()))


def tidy(name):
    """Court registries shout. Only the case of the letters is changed, and words without vowels stay (VDPP)."""
    forms = {"CO.": "Co.", "LTD.": "Ltd.", "INC.": "Inc.", "INC": "Inc", "CORP.": "Corp.", "LTD": "Ltd", "CO": "Co", "CORP": "Corp"}
    words = [forms.get(w.strip(","), w.strip(",")) + "," * w.endswith(",") if w.strip(",") in forms
             else re.sub(r"[A-Z]{4,}", lambda m: m.group().title() if re.search("[AEIOU]", m.group()) else m.group(), w)
             for w in name.split(" ")]
    return " ".join(words) if name.isupper() else name


def short(name):
    """The name as people say it, for an email: no trade-name tail and no legal form."""
    name = re.split(r",? d/b/a ", tidy(name))[0].rstrip(", ").removeprefix("The ")
    tail = r",? (LLC|L\.L\.C\.|Inc|Inc\.|INC\.|Corp|Corp\.|Corporation|Ltd|Ltd\.|LTD\.|Limited|Co|Co\.|CO\.|LP|AB|OY|Oy|B\.V\.|AG|GmbH|Company)$"
    while re.search(tail, name):
        name = re.sub(tail, "", name).rstrip(", ")
    return name


def opponents(lead):
    """Names on the other side of the main case, as the court data spells them."""
    event = lead["key_event"]
    keys, parties = event["opponents"], event["case"]["parties"]
    return [tidy(p) for p in parties if any(same(p, k) for k in keys)]


def pick_accounts(leads, top, size):
    """The top list first, then the best remaining watchlist companies with an open case."""
    rest = [l for l in leads if not l["excluded_reason"] and l["region_source"] == "watchlist"
            and not l["key_event"]["case"]["date_terminated"] and not any(l is t for t in top)]
    return top + rest[:size - len(top)]


def long_date(iso):
    d = date.fromisoformat(iso)
    return f"{d:%B} {d.day}"


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def draft_email(lead, contact, lookback):
    """A first email built only from court data. Lines that lack data are left out."""
    event, case = lead["key_event"], lead["key_event"]["case"]
    company, other = lead["company"], short((opponents(lead) or ["the plaintiff"])[0])
    numbers = lead["complaint"]["patents"] if lead["complaint"] else []
    shorts = [f"'{n[-3:]}" for n in numbers]
    court = case["court"]
    if event["trigger"] == "declaratory_plaintiff":
        subject = f"{company} v. {other}: the prior art side"
        opening = f"On {long_date(case['date_filed'])} {company} asked the {court} to clear it of {other}'s patent claims."
    else:
        subject = f"Prior art for the {other} case" if not numbers else (
            f"Prior art for {other}'s {shorts[0]} patent" if len(numbers) == 1 else f"Prior art for {other}'s {len(numbers)} patents")
        opening = f"On {long_date(case['date_filed'])} {other} filed a patent case against {company} in the {court}."
    lines = [opening]
    if len(numbers) == 1:
        lines.append(f"It rests on one patent, the {shorts[0]} patent, so one strong reference can change the case.")
    elif numbers:
        listed = ", ".join(shorts[:4]) + (" and more" if len(shorts) > 4 else "")
        lines.append(f"The complaint names {len(numbers)} patents ({listed}), so there is a lot of prior art to cover before the defence is set.")
    elif lead["dispute_count"] > 1:
        span = "twelve months" if lookback else "thirty days"
        lines.append(f"It is one of {lead['dispute_count']} separate US patent disputes against {company} that we found in the last {span}.")
    pharma = "271(e)" in case["cause"] or "ANDA" in case["cause"]
    lines += [PHARMA if pharma else AGENTS, ASK]
    hello = f"Dear {contact['name']}," if contact.get("name") else f"Dear {company} legal team,"
    return [f"Subject: {subject}", hello, *lines]


def other_cases(lead):
    return [e for e in lead["events"] if e["trigger"] in ACCUSED and e is not lead["key_event"]]
