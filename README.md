# patent-trigger-engine

Finds 100 companies in live US patent disputes and picks the ten best customers for [Stilta](https://www.stilta.com/), which builds AI agents for patent work.

A patent team is most likely to try a new tool when it has a live matter. This project finds those matters in public court data, reads the complaints and ranks the companies. Every company comes with a legal contact, company facts, the case and a first email.

**Start here:** download [`output/top10.html`](output/top10.html) and open it in a browser. For a plain-language walkthrough, read [How it works](docs/how-it-works.md). For the sales steps after the first email, read the [playbook](docs/playbook.md).

## Run it

You need Python 3.12 and a free [CourtListener](https://www.courtlistener.com/) API token. There is nothing to install.

```bash
cp .env.example .env      # then add your token to .env
python run.py             # use --as-of YYYY-MM-DD for a fixed date
python -m unittest discover -s tests
```

A first run takes more than one hour because the API allows 5 calls a minute, 50 an hour and 125 a day. Every answer is saved in `cache/`. If the daily quota runs out, run the command again later and it continues where it stopped.

## What you get

| File | Content |
|---|---|
| `output/top10.html` | The ten best accounts in detail, then companies 11 to 100 with search and a region filter |
| `output/accounts.csv` | The same 100 companies for a CRM import: contact, company, case and email draft |
| `output/all_leads.csv` | Every lead with its score, sub-scores, flags and source links |

Each of the 100 companies has:

| Part | Where it comes from |
|---|---|
| Contact: name, title, phone, email | `contacts.csv`, researched by hand from public pages, each detail with a source link |
| Company: what it does, industry, headquarters, staff, website | Wikidata. Phone numbers of listed companies come from SEC EDGAR |
| Case: parties, court, judge, law firms, patents, status, other cases | CourtListener |
| First email | Written for the top ten. Built from a template with the facts of the case for the rest |

If no switchboard or direct number is found, the best published number is used and labelled. Email addresses are never guessed. Anything missing says "unknown".

## How the score works

The score goes from 0 to 100. All weights are in [`config.json`](config.json).

| Part | Points | What it measures |
|---|---|---|
| Dispute weight | 20 | Serious opponent, number of patents, length of the complaint |
| Region | 20 | Nordic first, then the rest of Europe, then the US |
| Freshness | 15 | Days since the newest case was filed |
| Size and patents | 15 | Headcount and patent portfolio |
| Repeat disputes | 10 | Number of different opponents |
| Fit | 10 | Accused, case still open, early stage |
| In-house IP | 10 | A source shows an in-house IP role or team |

A missing fact gives zero points. It is never estimated. A closed case gives no dispute weight and cannot put a company on the list.

## Add a company

1. Add a line to `companies.csv`. Put the exact Wikipedia page title in the last column to get company facts.
2. Add a line to `contacts.csv`. A name, phone or email without a source link stops the run.
3. Run `python run.py`. It prints which of the 100 accounts still lack a named contact.

## Project layout

| Path | Purpose |
|---|---|
| `run.py` | Runs the whole flow |
| `engine/client.py` | API calls, rate limits and cache |
| `engine/pipeline.py` | Party roles, matching, de-duplication, scoring and selection |
| `engine/profiles.py` | Company facts from Wikidata and SEC EDGAR |
| `engine/accounts.py` | Contacts, the 100 accounts and the email drafts |
| `engine/report.py` | Builds the HTML page |
| `companies.csv` | Companies to look for |
| `contacts.csv` | Legal contact per company, each detail with a source link |
| `company_facts.csv` | Extra company facts, each with a source link |
| `opponents.csv` | Opponents shown by a source to sell products of their own |
| `briefs.json`, `notes.json` | Written analysis and page text |

## Limitations

- **CourtListener does not have every case.** It depends on documents that users and courts share. LEGO's first case against May Patents, in Texas, did not show up in the search.
- Only US courts are covered, and only cases filed under nature of suit 830 (patent). Generic drug cases filed under code 835 are not included.
- Nordic companies are searched 12 months back. Everyone else is searched 30 days back, so their repeat disputes are undercounted.
- Complaints are read for the 100 leading candidates, when a free copy exists. In the published run, 83 were not fetched because the daily quota ran out. They are marked "not read yet" and get no dispute points. A later run fills them in and can change the order.
- Contacts go out of date. Some sources are old or third-party, and those have a note on what to confirm. 18 of the 100 companies have no named contact yet, and most have no published email address.
- When no legal lead is public, the contact is another executive, often the CEO.
- Several patent counts are third-party estimates.
- Dispute weight is a rule of thumb. A short complaint can still be a serious case.
- The analysis in `briefs.json` was drafted with AI from the complaints. It is not legal advice and does not update itself. If a company gets a new leading case, the old brief is hidden and the page falls back to the case facts and the email template.
- Parties that may be private individuals are left out of the CSV. Names can still appear in official case titles.

## Data and privacy

Case data comes from the CourtListener API, run by Free Law Project. The API token stays in `.env`, which is not committed. Contacts are people in their professional role, taken from public pages. Follow the rules for personal data and cold outreach in each country before using them, and remove a person who asks for it. The tool sends no emails.
