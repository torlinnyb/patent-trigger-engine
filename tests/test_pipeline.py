import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import accounts
from engine import client as api
from engine import pipeline as p
from engine import profiles
from engine import report

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text())
NOTES = json.loads((Path(__file__).resolve().parent.parent / "notes.json").read_text())
LEGO = {"company": "LEGO", "aliases": ["Lego System", "Lego Systems"], "country": "DK", "region": "nordic"}
KONE = {"company": "KONE", "aliases": ["Kone Inc"], "country": "FI", "region": "nordic"}


def case(name, parties, cause="35:271 Patent Infringement", texts=(), docket_id=1, number="2:26-cv-00001",
         filed="2026-12-01", court="txed"):
    return p.make_case({
        "docket_id": docket_id, "caseName": name, "docketNumber": number, "court_id": court, "dateFiled": filed,
        "dateTerminated": None, "cause": cause, "suitNature": "830 Patent", "party": parties,
        "court": "District Court, E.D. Texas", "court_citation_string": "E.D. Tex.", "docket_absolute_url": f"/docket/{docket_id}/x/", "recap_documents": [{"description": t} for t in texts]})


class Roles(unittest.TestCase):
    def test_caption(self):
        c = case("OLLNOVA LTD. v. TRANE U.S. INC.", ["TRANE U.S. INC.", "OLLNOVA LTD."])
        self.assertEqual(p.resolve_role(c, "TRANE U.S. INC."), ("defendant", "case_name"))
        self.assertEqual(p.resolve_role(c, "OLLNOVA LTD.")[0], "plaintiff")

    def test_complaint_text_names_other_defendants(self):
        c = case("UVA v. Broadcom Inc.", ["AT&T Inc.", "UVA"],
                 texts=["COMPLAINT against AT&T Inc., Broadcom Inc. ( Filing fee $ 411.), filed by UVA. (Attachments: # 1)"])
        self.assertEqual(p.resolve_role(c, "AT&T Inc."), ("defendant", "complaint_text"))
        self.assertEqual(p.resolve_role(c, "UVA")[0], "plaintiff")

    def test_unknown_and_conflict_are_unclear(self):
        self.assertEqual(p.resolve_role(case("A Inc v. B Inc", ["C Inc"]), "C Inc")[0], "unclear")
        c = case("A Inc v. B Inc", ["A Inc"], texts=["COMPLAINT against A Inc, filed by B Inc. (x)"])
        self.assertEqual(p.resolve_role(c, "A Inc"), ("unclear", "conflict"))

    def test_registry_wins_and_double_role_is_unclear(self):
        c = case("A Inc v. B Inc", ["A Inc"])
        self.assertEqual(p.resolve_role(c, "A Inc", [{"name": "A INC.", "roles": ["Defendant"]}]),
                         ("defendant", "party_registry"))
        both = [{"name": "A Inc", "roles": ["Plaintiff", "Defendant"]}]
        self.assertEqual(p.resolve_role(c, "A Inc", both)[0], "unclear")
        counter = [{"name": "A Inc", "roles": ["Plaintiff", "Counter Defendant"]}]
        self.assertEqual(p.resolve_role(c, "A Inc", counter)[0], "plaintiff")


class Matching(unittest.TestCase):
    def test_whole_words_only(self):
        self.assertEqual(p.match_company("LEGO SYSTEMS, INC.", [LEGO, KONE]), LEGO)
        self.assertIsNone(p.match_company("Legos Systemsware Inc", [LEGO, KONE]))
        self.assertIsNone(p.match_company("Konecranes Inc", [KONE]))

    def test_normalisation(self):
        self.assertEqual(p.norm("Össur Ørsted A/S"), "ossur orsted as")
        self.assertEqual(p.core("Broadcom Corporation"), p.core("BROADCOM, Corp."))

    def test_legal_form(self):
        self.assertEqual(p.region_from_legal_form("Foo A/S"), "nordic")
        self.assertEqual(p.region_from_legal_form("Foo GmbH"), "europe")
        self.assertEqual(p.region_from_legal_form("Foo Inc."), "unknown")


class Leads(unittest.TestCase):
    def leads(self, *cases, config=CONFIG):
        return {l["company"]: l for l in p.build_leads(list(cases), [LEGO], {}, config)}

    def test_declaratory_plaintiff_is_labelled(self):
        c = case("Lego Systems, Inc. v. May Patents Ltd.", ["May Patents Ltd.", "Lego Systems, Inc."],
                 "28:2201 Declaratory Judgment")
        self.assertEqual(self.leads(c)["LEGO"]["trigger_type"], "declaratory_plaintiff")

    def test_enforcing_company_is_not_a_lead(self):
        found = self.leads(case("Lego Systems, Inc. v. Foo Inc", ["Lego Systems, Inc.", "Foo Inc"]))
        self.assertNotIn("LEGO", found)
        self.assertIn("Foo Inc", found)

    def test_subsidiaries_count_as_one_case(self):
        c = case("Foo Inc v. Lego Systems, Inc.", ["Foo Inc", "Lego Systems, Inc.", "Lego System A/S"],
                 texts=["COMPLAINT against Lego System A/S, Lego Systems, Inc., filed by Foo Inc. (x)"])
        self.assertEqual(len(self.leads(c)["LEGO"]["events"]), 1)

    def test_exclusions_and_severed_flag(self):
        c = case("Foo Inc v. Genentech Roche Inc", ["Foo Inc", "Genentech Roche Inc"], texts=["ORDER granting motion to sever"])
        lead = self.leads(c)["Genentech Roche Inc"]
        self.assertEqual(lead["excluded_reason"], "existing Stilta customer")
        self.assertIn("severed_from_older_case", lead["flags"])

    def test_patent_owner_in_declaratory_action_is_excluded(self):
        c = case("Foo Inc v. Lego Systems, Inc.", ["Foo Inc", "Lego Systems, Inc."], "28:2201 Declaratory Judgment")
        self.assertIn("patent owner", self.leads(c)["LEGO"]["excluded_reason"])

    def test_appeal_never_leads_and_one_plaintiff_is_one_dispute(self):
        parties = ["Foo Inc", "Lego Systems, Inc."]
        appeal = case("Foo Inc v. Lego Systems, Inc.", parties, docket_id=9, filed="2026-12-20", court="cafc")
        suits = [case("Foo Inc v. Lego Systems, Inc.", parties, docket_id=i, filed="2026-10-01") for i in (1, 2)]
        lead = self.leads(appeal, *suits)["LEGO"]
        self.assertEqual(lead["events"][0]["case"]["date_filed"], "2026-10-01")
        self.assertEqual(p.disputes(lead), 1)
        self.assertIn("appeal only", self.leads(appeal)["LEGO"]["excluded_reason"])

    def test_dedupe(self):
        a, b = case("A v. B", []), case("A v. B", [], docket_id=2, number="2:26-cv-00001-JRG")
        other_court = case("A v. B", [], docket_id=3, court="ded")
        self.assertEqual(len(p.dedupe([a, a, b, other_court])), 2)

    def test_score_bounds_and_unknown_facts(self):
        c = case("Foo Inc v. Lego Systems, Inc.", ["Foo Inc", "Lego Systems, Inc."], filed="2026-12-23")
        lead = self.leads(c)["LEGO"]
        self.assertEqual(p.score(lead, {}, CONFIG, "2026-12-23")["scores"]["size_patents"], 0)
        facts = {"LEGO": {k: {"tier": "high"} for k in ("size", "patents", "in_house_ip")}}
        lead["events"] = [{**lead["events"][0], "opponents": [str(i)]} for i in range(4)]
        read = {1: {"pages": 40, "patents": ["1", "2", "3"], "url": "u"}}
        self.assertEqual(p.score(lead, facts, CONFIG, "2026-12-23", read, ["0"])["total"], 100)
        self.assertEqual(sum(CONFIG["weights"].values()), 100)


class Stakes(unittest.TestCase):
    def test_read_complaint(self):
        doc = {"attachment_number": None, "page_count": 38, "absolute_url": "/docket/1/1/x/",
               "plain_text": "COMPLAINT. U.S. Patent No. 11,079,118 (the '118 patent). The '118 patent cites 9,111,222. $ 9,000,000"}
        exhibit = {**doc, "attachment_number": 1, "plain_text": "COMPLAINT 12,000,000"}
        found = p.read_complaint([{"recap_documents": [exhibit, doc]}])
        self.assertEqual((found["pages"], found["patents"]), (38, ["11,079,118"]))
        order = {**doc, "plain_text": "REPORT AND RECOMMENDATION"}
        self.assertIsNone(p.read_complaint([{"recap_documents": [order]}]))

    def test_serious_dispute_beats_short_filing_and_unread_is_zero(self):
        event = {"trigger": "defendant", "opponents": ["whirlpool"]}
        long, short = {"pages": 38, "patents": list("abc")}, {"pages": 4, "patents": ["a"]}
        self.assertEqual(p.stakes(event, long, ["Whirlpool"], CONFIG), 1.0)
        self.assertEqual(p.stakes(event, short, [], CONFIG), 0.1)
        self.assertEqual(p.stakes(event, None, [], CONFIG), 0)

    def test_closed_case_gives_no_weight(self):
        old = {**case("Foo Inc v. Lego Systems, Inc.", ["Foo Inc", "Lego Systems, Inc."], docket_id=1), "date_terminated": "2026-12-10"}
        new = case("Bar Inc v. Lego Systems, Inc.", ["Bar Inc", "Lego Systems, Inc."], docket_id=2, number="2:26-cv-00002", filed="2026-12-02")
        read = {1: {"pages": 40, "patents": ["1", "2", "3"], "url": "https://x.se/1"}}
        lead = p.score(p.build_leads([old, new], [LEGO], {}, CONFIG)[0], {}, CONFIG, "2026-12-23", read)
        self.assertEqual((lead["key_event"]["case"]["docket_id"], lead["stakes_share"]), (2, 0))

    def test_top_list_limits(self):
        def lead(name, region, docket, share=1.0):
            return {"company": name, "region": region, "excluded_reason": "", "stakes_share": share,
                    "key_event": {"case": {"docket_id": docket, "date_terminated": None}}}
        leads = [lead("A", "us", 1), lead("B", "us", 2), lead("C", "us", 3), lead("D", "europe", 4),
                 lead("E", "europe", 4), lead("Weak", "nordic", 5, 0.1), lead("F", "nordic", 6)]
        self.assertEqual([l["company"] for l in p.select_top(leads, CONFIG)], ["A", "B", "D", "F"])


class Privacy(unittest.TestCase):
    def test_possible_individuals_are_left_out(self):
        def lead(name, reason="role unclear, needs manual check", source="legal_form"):
            return {"events": [{"parties": [name]}], "excluded_reason": reason, "region_source": source}
        self.assertTrue(p.may_be_person(lead("Jane Q. Example")))
        self.assertFalse(p.may_be_person(lead("Example Tools LLC")))
        self.assertFalse(p.may_be_person(lead("Oura", source="watchlist")))


class Report(unittest.TestCase):
    def test_source_links_and_escaping(self):
        self.assertEqual(report.rich("<b> [[a & b|https://x.se/1]] end"), '&lt;b&gt; <a href="https://x.se/1">a &amp; b</a> end')
        with self.assertRaises(ValueError):
            report.link("javascript:alert(1)", "x")

    def lead(self, complaint=None):
        lead = p.score(p.build_leads([case("Foo Inc v. Lego Systems, Inc.", ["Foo Inc", "Lego Systems, Inc.", "Jane Doeson"], docket_id=7)],
                                     [LEGO], {}, CONFIG)[0], {}, CONFIG, "2026-12-23", {7: complaint})
        return {**lead, "searched_year": True}

    def test_old_brief_is_not_shown_for_a_new_case(self):
        self.assertIsNone(report.current(self.lead(), {"LEGO": {"dockets": [99], "line": "OLD"}}))

    def test_email_uses_only_known_facts(self):
        text = " ".join(accounts.draft_email(self.lead(), {}, True))
        self.assertIn("Dear LEGO legal team, On December 1 Foo filed a patent case against LEGO in the Eastern District of Texas.", text)
        self.assertNotIn("It rests on", text)
        read = {"pages": 9, "patents": ["9,000,118"], "url": "https://x.se/1"}
        text = " ".join(accounts.draft_email(self.lead(read), {"name": "Ann Ek"}, True))
        self.assertIn("Dear Ann Ek,", text)
        self.assertIn("one patent, the '118 patent", text)

    def test_missing_facts_are_unknown_and_people_are_not_named(self):
        html = report.render([self.lead()], 1, {}, {}, {}, {}, CONFIG, "2026-12-23", 1, NOTES)
        self.assertIn("<dt>Phone</dt><dd>" + report.UNKNOWN, html)
        self.assertNotIn("Doeson", html)


class Contacts(unittest.TestCase):
    def test_every_detail_needs_a_source(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.csv"
            path.write_text("company|name|person_source|phone|phone_source|email|email_source\nX|Ann Ek|||||\n")
            with self.assertRaises(SystemExit):
                accounts.load_contacts(path)

    def test_company_number_fills_in_for_missing_phone(self):
        found = accounts.contact_for("X", {}, {"X": {"phone": "+46 8 1", "phone_source": "https://www.wikidata.org/wiki/Q1"}})
        self.assertEqual((found["phone"], found["phone_label"]), ("+46 8 1", "Company number, Wikidata"))

    def test_headcount_tiers(self):
        fact = profiles.size_fact({"employees": "12,500 (2025)", "source": "https://x.se/1"})
        self.assertEqual((fact["tier"], fact["value"]), ("high", "12,500 (2025) employees"))
        self.assertIsNone(profiles.size_fact({}))


class ApiClient(unittest.TestCase):
    def test_rate_windows(self):
        self.assertEqual(api.wait_needed([100] * 4, 110), 0)
        self.assertEqual(api.wait_needed([100] * 5, 110), 51)
        self.assertEqual(api.wait_needed([100] * 50, 200), 3501)
        self.assertEqual(api.wait_needed([100] * 125, 4000), 82501)

    def test_429_backoff_then_cache(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(api.time, "sleep") as sleep:
            throttled = urllib.error.HTTPError("u", 429, "slow", {"Retry-After": "7"}, io.BytesIO())
            with mock.patch.object(api.urllib.request, "urlopen", side_effect=[throttled, io.BytesIO(b'{"ok": 1}')]) as call:
                c = api.Client("t", folder)
                self.assertEqual(c.get("search/"), {"ok": 1})
                self.assertEqual(c.get("search/"), {"ok": 1})
                self.assertEqual(call.call_count, 2)
                sleep.assert_called_once_with(8)

    def test_token_never_sent_to_other_host(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ValueError):
            api.Client("t", folder).get("https://example.com/")


if __name__ == "__main__":
    unittest.main()
