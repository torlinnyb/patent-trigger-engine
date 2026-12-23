"""Render output/top10.html. Dates, parties and docket numbers come from the API data, never from briefs.json."""
import re
from datetime import date
from html import escape

from engine.accounts import contact_for, draft_email, is_company, opponents, other_cases, plural, short, tidy

REGION = {"nordic": "Nordic", "europe": "Europe", "us": "US", "other": "Rest of world", "unknown": "Unknown"}
LABELS = {"stakes": "Dispute weight", "region": "Region", "freshness": "Freshness", "size_patents": "Size and patents",
          "repeat": "Repeat disputes", "fit": "Fit", "in_house_ip": "In-house IP"}
COUNTRY = {"SE": "Sweden", "DK": "Denmark", "FI": "Finland", "NO": "Norway", "IS": "Iceland", "DE": "Germany",
           "FR": "France", "GB": "United Kingdom", "NL": "Netherlands", "ES": "Spain", "IT": "Italy", "CH":
           "Switzerland", "LV": "Latvia", "LT": "Lithuania", "AD": "Andorra", "AT": "Austria", "BE":
           "Belgium", "US": "United States", "CA": "Canada", "CN": "China", "HK": "Hong Kong", "JP": "Japan",
           "KR": "South Korea", "TW": "Taiwan", "IN": "India", "AE": "United Arab Emirates", "AU":
           "Australia", "IL": "Israel", "BR": "Brazil", "LU": "Luxembourg"}
UNKNOWN = '<span class="soft">unknown</span>'
CSS = """
:root{--ink:#12211c;--soft:#52625c;--line:#d9e0dd;--paper:#fff;--wash:#f2f6f4;--accent:#0b6b4f}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}
main{max-width:1040px;margin:0 auto;padding:56px 24px 72px}
h1{font-size:clamp(30px,5vw,44px);line-height:1.1;letter-spacing:-.025em;margin:0 0 16px;max-width:20ch;text-wrap:balance}
h2{font-size:25px;letter-spacing:-.015em;margin:64px 0 8px}h3{font-size:23px;letter-spacing:-.01em;margin:0}
h4{font-size:14px;margin:22px 0 4px;color:var(--accent)}p{margin:0 0 12px;max-width:68ch}
a{color:var(--accent);text-underline-offset:3px}
a:focus-visible,summary:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.lead{font-size:19px;color:var(--soft)}.soft{color:var(--soft)}.small{font-size:14px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;margin-top:20px}
th{text-align:left;font-size:13px;color:var(--soft);font-weight:500}th,td{padding:11px 14px 11px 0;border-bottom:1px solid var(--line);vertical-align:top}
.n{font-variant-numeric:tabular-nums;white-space:nowrap}td b a{color:inherit;text-decoration:none}td b a:hover{text-decoration:underline}
article{border-top:1px solid var(--line);padding:36px 0 28px}
.head{display:flex;justify-content:space-between;gap:16px;align-items:baseline}.score{font-size:23px;font-variant-numeric:tabular-nums;color:var(--accent)}
.line{font-size:18px;margin:6px 0 0}.cols{display:grid;grid-template-columns:1fr 1fr;gap:0 40px}
dl{display:grid;grid-template-columns:max-content 1fr;gap:5px 18px;margin:0;font-size:15px}dt{color:var(--soft)}dd{margin:0;min-width:0;overflow-wrap:anywhere}
.mail{background:var(--wash);border-radius:8px;padding:18px 20px 8px;max-width:74ch}.mail p:first-child{font-weight:600}
button{font:inherit;font-size:14px;color:var(--accent);background:none;border:1px solid var(--line);border-radius:6px;padding:4px 12px;margin:8px 0 0;cursor:pointer}
button:hover{border-color:var(--accent)}
ul.t{margin:0;padding-left:20px;max-width:68ch}ul.t li{margin:4px 0}summary{cursor:pointer;color:var(--accent);font-weight:500;padding:4px 0}
article>details{margin-top:18px}
.row{border-bottom:1px solid var(--line)}.row>summary{display:grid;grid-template-columns:34px minmax(150px,1fr) 2fr 44px;gap:14px;color:inherit;font-weight:400;padding:12px 0;list-style:none}
.row>summary::-webkit-details-marker{display:none}.row>summary:hover b{text-decoration:underline}.row[open]>summary{border-bottom:1px dashed var(--line)}
.body{padding:4px 0 28px}.tools{display:flex;gap:12px;flex-wrap:wrap;margin:20px 0 8px}
input,select{font:inherit;padding:8px 12px;border:1px solid var(--line);border-radius:6px;background:var(--paper);color:inherit}input{flex:1 1 240px;min-width:0}
@media(max-width:720px){main{padding:36px 18px}.wide{display:none}.cols{grid-template-columns:1fr}
.row>summary{grid-template-columns:28px 1fr 40px}.row>summary .what{grid-column:2/4;grid-row:2}dl{grid-template-columns:1fr;gap:0}dd{margin-bottom:8px}}
@media print{main{padding:0}article{break-inside:avoid}.tools,button{display:none}}
"""
SCRIPT = """
const q=document.getElementById('q'),r=document.getElementById('r'),rows=[...document.querySelectorAll('.row')],none=document.getElementById('none');
function sift(){const t=q.value.trim().toLowerCase();let shown=0;
rows.forEach(x=>{x.hidden=!((!r.value||x.dataset.region===r.value)&&(!t||x.textContent.toLowerCase().includes(t)));shown+=!x.hidden});none.hidden=shown>0}
q.addEventListener('input',sift);r.addEventListener('change',sift);
document.addEventListener('click',async e=>{const b=e.target.closest('button[data-copy]');if(!b)return;
const text=[...b.previousElementSibling.querySelectorAll('p')].map(p=>p.textContent).join('\\n\\n');
try{await navigator.clipboard.writeText(text);b.textContent='Copied'}catch{b.textContent='Copy failed, select the text'}
setTimeout(()=>b.textContent='Copy email',2000)});
"""


def link(url, text):
    if not url.startswith("https://"):
        raise ValueError(f"Not a secure source link: {url}")
    return f'<a href="{escape(url)}">{escape(text)}</a>'


def rich(text):
    """Escape text and turn [[words|https://source]] into a source link."""
    parts = re.split(r"\[\[(.+?)\|(https://.+?)\]\]", text)
    return "".join(link(parts[i + 1], p) if i % 3 == 1 else "" if i % 3 == 2 else escape(p) for i, p in enumerate(parts))


def day(iso):
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


def bullets(items):
    return '<ul class="t">' + "".join(f"<li>{rich(i)}</li>" for i in items) + "</ul>"


def facts_list(pairs):
    return "<dl>" + "".join(f"<dt>{escape(k)}</dt><dd>{v or UNKNOWN}</dd>" for k, v in pairs) + "</dl>"


def sourced(value, source, label=""):
    if not value:
        return ""
    return escape(value) + (f' <span class="soft">{escape(label)}</span>' if label else "") + f" ({link(source, 'source')})"


def contact_block(contact, brief):
    role = contact.get("title") or (brief or {}).get("role", "")
    pairs = [("Name", sourced(contact.get("name"), contact.get("person_source"))),
             ("Title" if contact.get("name") else "Ask for", escape(role)),
             ("Phone", sourced(contact.get("phone"), contact.get("phone_source"), contact.get("phone_label"))),
             ("Email", sourced(contact.get("email"), contact.get("email_source"), contact.get("email_label")))]
    if brief and contact.get("name"):
        pairs.append(("Also ask for", escape(brief["role"])))
    if contact.get("note"):
        pairs.append(("Check", escape(contact["note"])))
    return "<h4>Contact</h4>" + facts_list(pairs)


def company_block(lead, profile, facts):
    size = facts.get(lead["company"], {}).get("size")
    about = profile.get("about", "")
    website = profile.get("website", "").replace("http://", "https://")
    pairs = [("What they do", escape(about[:1].upper() + about[1:])),
             ("Industry", escape(profile.get("industry", ""))),
             ("Headquarters", escape(", ".join(filter(None, [profile.get("headquarters"), COUNTRY.get(lead["country"], lead["country"])])))),
             ("Employees", sourced(size["value"].replace(" employees", ""), size["source_url"]) if size else ""),
             ("Founded", escape(profile.get("founded", ""))),
             ("Website", link(website, re.sub(r"^https://(www\.)?|/$", "", website)) if website else ""),
             ("Source", link(profile["source"], "Wikidata") if profile else "")]
    return "<h4>Company</h4>" + facts_list(pairs)


def listed(names, limit=6):
    """Companies only. People named as parties are counted, not shown."""
    shown = [escape(tidy(n)) for n in names if is_company(n)]
    more = len(names) - len(shown[:limit])
    return ", ".join(shown[:limit]) + (f" and {more} more" if more and shown else f"{more} not shown" if more else "")


def case_block(lead):
    event, case, complaint = lead["key_event"], lead["key_event"]["case"], lead["complaint"]
    other = [p for p in case["parties"] if tidy(p) not in opponents(lead) and p not in event["parties"]]
    patents = ", ".join(link(f"https://patents.google.com/patent/US{n.replace(',', '')}", f"US {n}") for n in (complaint or {}).get("patents", [])[:14])
    pages = (f"{link(complaint['url'], plural(complaint['pages'], 'page'))}" if complaint else '<span class="soft">not read yet</span>')
    pairs = [("Case", link(case["url"], case["case_name"])), ("Docket", escape(case["docket_number"])),
             ("Court", escape(case["court"])), ("Filed", day(case["date_filed"])),
             ("Status", f"Closed {day(case['date_terminated'])}" if case["date_terminated"] else "Open"),
             ("Role", "The company filed this case to clear itself" if event["trigger"] == "declaratory_plaintiff" else "Defendant"),
             ("Other side", listed(opponents(lead))), ("Also named", listed(other)) if other else None,
             ("Judge", escape(case["judge"])), ("Legal basis", escape(case["cause"])), ("Jury demand", escape(case["jury"])),
             ("Law firms", escape(", ".join(case["firms"][:6]))), ("Complaint", pages),
             ("Patents", patents or ('<span class="soft">not read yet</span>' if not complaint else ""))]
    more = "".join(f"<li>{day(e['case']['date_filed'])}: {link(e['case']['url'], e['case']['case_name'])}, {escape(e['case']['docket_number'])} "
                   f"({escape(e['case']['court_short'])}{', closed' if e['case']['date_terminated'] else ''})</li>" for e in other_cases(lead)[:6])
    return "<h4>The case</h4>" + facts_list([p for p in pairs if p]) + (
        f'<h4>Other cases against the company</h4><ul class="t small">{more}</ul>' if more else "")


def mail(lines):
    return ('<h4>First email, draft</h4><div class="mail">' + "".join(f"<p>{escape(p)}</p>" for p in lines)
            + '</div><button type="button" data-copy>Copy email</button>')


def evidence(lead, facts):
    known = facts.get(lead["company"], {})
    rows = "".join(f"<li>{escape(f['value'])} ({link(f['source_url'], 'source')})</li>" for f in known.values())
    missing = [n for k, n in (("size", "headcount"), ("patents", "patent count"), ("in_house_ip", "in-house IP team")) if k not in known]
    rows += f"<li>{', '.join(missing).capitalize()}: unknown, gives no points</li>" if missing else ""
    parts = ", ".join(f"{LABELS[k]} {v:g}" for k, v in lead["scores"].items())
    return f'<details><summary>How the score adds up</summary><p class="small">{parts}</p><ul class="t small">{rows}</ul></details>'


def current(lead, briefs):
    """The brief for this lead, unless it was written about another case."""
    brief = briefs.get(lead["company"])
    return brief if brief and lead["key_event"]["case"]["docket_id"] in brief["dockets"] else None


def email_for(lead, brief, contact):
    if not brief:
        return draft_email(lead, contact, lead["searched_year"])
    subject, *body = brief["email"]
    return [subject, f"Dear {contact['name']}," if contact.get("name") else f"Dear {lead['company']} legal team,", *body]


def headline(lead, brief):
    if brief:
        return brief["line"]
    case, other = lead["key_event"]["case"], short((opponents(lead) or ["The plaintiff"])[0])
    if lead["key_event"]["trigger"] == "declaratory_plaintiff":
        return f"Went to court to clear itself of {other}'s patents, {day(case['date_filed'])}."
    count = len(lead["complaint"]["patents"]) if lead["complaint"] else 0
    return f"Sued by {other}{' on ' + plural(count, 'patent') if count else ''}, {day(case['date_filed'])}."


def details(lead, brief, contact, profile, facts):
    story = plan = ""
    if brief:
        story = f'<h4>What happened</h4><p>{rich(brief["what"])}</p><h4>Why now</h4><p>{rich(brief["why_now"])}</p>'
        plan = "".join(f"<h4>{title}</h4><p>{rich(brief[key])}</p>" for key, title in (
            ("test", "Suggested test"), ("objection", "Likely objection"), ("ask_first", "First question to ask")) if key in brief)
        plan = (f'<details><summary>Test plan</summary>{plan}'
                f'<h4>What the test must prove</h4>{bullets(brief["prove"])}</details>')
    return (f'<div class="cols"><div>{contact_block(contact, brief)}</div><div>{company_block(lead, profile, facts)}</div></div>'
            f'{story}{case_block(lead)}{mail(email_for(lead, brief, contact))}{plan}{evidence(lead, facts)}')


def render(accounts, top_size, briefs, facts, contacts, profiles, config, as_of, case_count, notes):
    cards = []
    for rank, lead in enumerate(accounts, 1):
        brief, company = current(lead, briefs), lead["company"]
        contact = contact_for(company, contacts, profiles)
        cards.append((rank, lead, headline(lead, brief), contact, details(lead, brief, contact, profiles.get(company, {}), facts)))
    summary = "".join(
        f'<tr><td class="n">{i}</td><td><b><a href="#a{i}">{escape(l["company"])}</a></b><br><span class="small soft">{REGION[l["region"]]}</span></td>'
        f'<td>{escape(line)}</td><td class="wide">{escape(c.get("name") or "unknown")}<br><span class="small soft">{escape(c.get("title", ""))}</span></td>'
        f'<td class="n">{l["total"]:g}</td></tr>' for i, l, line, c, _ in cards[:top_size])
    best = "".join(f'<article id="a{i}"><div class="head"><h3>{i}. {escape(l["company"])}</h3><span class="score" title="Score out of 100">{l["total"]:g}</span></div>'
                   f'<p class="line">{escape(line)}</p>{html}</article>' for i, l, line, _, html in cards[:top_size])
    rest = "".join(f'<details class="row" id="a{i}" data-region="{l["region"]}"><summary><span class="n soft">{i}</span><b>{escape(l["company"])}</b>'
                   f'<span class="what">{escape(line)}</span><span class="n">{l["total"]:g}</span></summary><div class="body">{html}</div></details>'
                   for i, l, line, _, html in cards[top_size:])
    regions = "".join(f'<option value="{k}">{v}</option>' for k, v in REGION.items() if any(l["region"] == k for l in accounts[top_size:]))
    weights = "".join(f"<li><b>{LABELS[k]}, {v} points.</b> {escape(notes['weights'][k])}</li>" for k, v in config["weights"].items())
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Stilta: {len(accounts)} companies in live patent disputes</title><style>{CSS}</style></head><body><main>
<h1>The {top_size} best customers for Stilta right now</h1>
<p class="lead">{rich(notes["intro"])}</p>
<p class="soft">{len(accounts)} companies ranked from {case_count} US patent cases. Data as of {day(as_of)}.</p>
<div class="scroll"><table><tr><th></th><th>Company</th><th>The matter</th><th class="wide">Contact</th><th>Score</th></tr>{summary}</table></div>
<h2>The top {top_size} in detail</h2>{best}
<h2>Companies {top_size + 1} to {len(accounts)}</h2><p class="soft">Open a row for the contact, the company, the case and a first email.</p>
<div class="tools"><input id="q" type="search" placeholder="Search company, plaintiff, court or industry" aria-label="Search">
<select id="r" aria-label="Region"><option value="">All regions</option>{regions}</select></div>{rest}<p id="none" class="soft" hidden>No company matches.</p>
<h2>How the score works</h2><ul class="t">{weights}</ul><p style="margin-top:16px">{rich(notes["selection"])}</p>
<h2>What the list does not cover</h2>{bullets(notes["limits"])}
</main><script>{SCRIPT}</script></body></html>
"""
