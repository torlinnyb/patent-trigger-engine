"""Company facts from open sources: Wikidata (profile, website, phone) and SEC EDGAR (phone of listed companies)."""
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

WIKIPEDIA = "https://en.wikipedia.org/w/api.php?"
WIKIDATA = "https://www.wikidata.org/w/api.php?"
AGENT = {"User-Agent": "patent-trigger-engine/0.2"}


def fetch(url, cache_dir="cache"):
    path = Path(cache_dir) / ("open_" + hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(4):
        time.sleep(0.3 + 5 * attempt)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=20) as response:
                body = json.load(response)
            if "error" in body:
                raise SystemExit(f"{url[:80]}: {body['error'].get('info')}")
            path.write_text(json.dumps(body))
            return body
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return {}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            pass
    print(f"no answer from {url[:80]}", flush=True)
    return {}


def best(entity, prop):
    """Values of the preferred claims that are still valid, newest first."""
    claims = [c for c in entity.get("claims", {}).get(prop, [])
              if c["rank"] != "deprecated" and "P582" not in c.get("qualifiers", {}) and "datavalue" in c["mainsnak"]]
    claims = [c for c in claims if c["rank"] == "preferred"] or claims

    def when(claim):
        dates = claim.get("qualifiers", {}).get("P585", [])
        return dates[0]["datavalue"]["value"]["time"][1:5] if dates and "datavalue" in dates[0] else ""
    return [(c["mainsnak"]["datavalue"]["value"], when(c)) for c in sorted(claims, key=when, reverse=True)]


def chunks(items, size=40):
    return [items[i:i + size] for i in range(0, len(items), size)]


def entities(ids, props):
    found = {}
    for part in chunks(ids):
        found.update(fetch(WIKIDATA + urllib.parse.urlencode({
            "action": "wbgetentities", "format": "json", "languages": "en", "props": props,
            "ids": "|".join(part)})).get("entities", {}))
    return found


def wikidata_ids(titles):
    """Wikipedia title -> Wikidata id, following renames and redirects."""
    found = {}
    for part in chunks(titles):
        query = fetch(WIKIPEDIA + urllib.parse.urlencode({
            "action": "query", "format": "json", "prop": "pageprops", "ppprop": "wikibase_item|disambiguation",
            "redirects": 1, "titles": "|".join(part)})).get("query", {})
        moved = {m["from"]: m["to"] for m in query.get("normalized", []) + query.get("redirects", []) if "tofragment" not in m}
        ids = {p["title"]: p["pageprops"]["wikibase_item"] for p in query.get("pages", {}).values()
               if "wikibase_item" in p.get("pageprops", {}) and "disambiguation" not in p["pageprops"]}
        for title in part:
            final = moved.get(moved.get(title, title), moved.get(title, title))
            if final in ids:
                found[title] = ids[final]
    return found


def profile(entity, names):
    """One company's facts. A fact that is missing is left out, never guessed."""
    label = lambda prop: [names[v["id"]] for v, _ in best(entity, prop) if v.get("id") in names]
    out = {"source": f"https://www.wikidata.org/wiki/{entity['id']}"}
    out["about"] = entity.get("descriptions", {}).get("en", {}).get("value")
    out["industry"] = ", ".join(label("P452")[:3])
    out["headquarters"] = ", ".join(p for p in label("P159")[:1] if not re.search("Headquarters|Plaza|Tower|Building", p))
    if best(entity, "P571"):
        out["founded"] = best(entity, "P571")[0][0]["time"][1:5]
    if best(entity, "P1128"):
        value, year = best(entity, "P1128")[0]
        out["employees"] = f"{int(float(value['amount'])):,}" + (f" ({year})" if year else "")
    if best(entity, "P856") and ".html" not in best(entity, "P856")[0][0]:   # old deep links are often dead
        out["website"] = best(entity, "P856")[0][0]
    if best(entity, "P1329"):
        out["phone"], out["phone_source"] = best(entity, "P1329")[0][0], out["source"]
    if best(entity, "P5531"):
        cik = best(entity, "P5531")[0][0].zfill(10)
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        filing = fetch(url)
        if filing.get("phone"):
            out["phone"], out["phone_source"] = filing["phone"], url
    return {k: v for k, v in out.items() if v}


def load_profiles(companies):
    ids = wikidata_ids(sorted({c["wikipedia"] for c in companies if c["wikipedia"]}))
    found = entities(sorted(set(ids.values())), "claims|descriptions")
    linked = sorted({v["id"] for e in found.values() for p in ("P452", "P159") for v, _ in best(e, p) if v.get("id")})
    names = {k: e["labels"]["en"]["value"] for k, e in entities(linked, "labels").items() if "en" in e.get("labels", {})}
    return {c["company"]: profile(found[ids[c["wikipedia"]]], names) for c in companies
            if ids.get(c["wikipedia"]) in found}


def size_fact(profile):
    """Headcount as a scoring fact, with the tiers from config.json's tier_rules."""
    if "employees" not in profile:
        return None
    count = int(profile["employees"].split(" ")[0].replace(",", ""))
    return {"tier": "high" if count >= 10000 else "medium" if count >= 500 else "low",
            "value": f"{profile['employees']} employees", "source_url": profile["source"]}
