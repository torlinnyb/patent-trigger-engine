# How it works

This guide explains the project without assuming that you know patents or code.

## The idea

Imagine a company that gets sued over a patent. Its patent team now has to answer hard questions quickly. Do we infringe? Is the patent even valid? Did someone else invent this earlier?

That is the moment when a better search tool is worth a conversation. US patent suits are public, so the moment can be found.

## Five words you need

| Word | Meaning |
|---|---|
| Complaint | The document that starts a lawsuit |
| Plaintiff and defendant | The one who sues, and the one who is sued |
| Docket | The court's list of everything filed in a case |
| Prior art | Evidence that an idea was already known before the patent |
| Declaratory judgment | A company asks the court to declare that it does not infringe, instead of waiting to be sued |

## The eight steps

```mermaid
flowchart TD
    A[1. Fetch cases] --> B[2. Remove duplicates]
    B --> C[3. Work out who is accused]
    C --> D[4. Remove poor fits]
    D --> E[5. Read the complaints]
    E --> F[6. Score every company]
    F --> G[7. Add contacts and company facts]
    G --> H[8. Pick ten, list 100 and build the page]
```

### 1. Fetch cases

The tool asks CourtListener two things. Have any of the Nordic companies on the watchlist been in a patent case in the last 12 months? Which new patent cases were filed in the US in the last 30 days?

In the published run this gave 192 cases.

### 2. Remove duplicates

The same case can appear in both searches. It is kept once, based on court and case number.

### 3. Work out who is accused

A search result lists the parties but not who sued whom. The tool checks the court's party list first, then the text of the filing, and last the case title. If the sources disagree or say nothing, the company is marked unclear and cannot reach the top list.

Some companies sue first to clear their product. LEGO is an example. These count as leads and are labelled, because the company is defending itself.

### 4. Remove poor fits

Existing Stilta customers are removed. So are companies that are only enforcing their own patents, and cases that are only appeals.

### 5. Read the complaints

This step separates a serious dispute from a light one. For the leading candidates the tool opens the complaint and checks three things:

| Question | Points towards a heavier dispute |
|---|---|
| Who is on the other side? | A company with its own products, or a company that went to court to defend itself |
| How many patents? | Three or more |
| How detailed is the complaint? | 30 pages or more |

A closed case gets no weight, because there is nothing left to help with.

Two examples from the published run:

| | Whirlpool v. Electrolux | Illuma v. Airbus |
|---|---|---|
| Opponent | Competing manufacturer | Not shown to sell products |
| Patents | 3 | 1 |
| Pages | 38 | 4 |
| Dispute weight | 20 of 20 | 2 of 20 |

Without this step, Airbus would have been on the top list.

### 6. Score every company

Seven parts add up to 100. Here is Electrolux:

| Part | Points | Reason |
|---|---|---|
| Dispute weight | 20 of 20 | See above |
| Region | 20 of 20 | Nordic |
| Freshness | 13 of 15 | Filed 48 days before the run |
| Size and patents | 15 of 15 | 39,000 employees and about 10,500 patents |
| Repeat disputes | 2 of 10 | One opponent in the period |
| Fit | 10 of 10 | Accused, open and early |
| In-house IP | 10 of 10 | A job ad describes a global patents team |
| **Total** | **90** | |

### 7. Add contacts and company facts

Company facts are fetched from Wikidata, and phone numbers of listed companies from the US financial regulator. No open database lists who runs the legal department, so names and titles were researched by hand and saved in `contacts.csv` with a link to each source.

If the head of legal is not public, the file names the closest executive. If nothing is found, the page says "unknown".

### 8. Pick ten, list 100 and build the page

The tool goes down the list and picks at most six Nordic, three other European and two US companies. It skips light disputes and takes only one company per case. If fewer than ten are good enough, the list gets shorter.

The next best companies fill the list up to 100. The top ten have a written brief. The others get an email draft built from the facts of their case.

## What is automatic and what is judgement

| Automatic, from data | Judgement, written by hand or with AI |
|---|---|
| Dates, parties, case numbers and links | Why the timing is right |
| Number of patents and pages | Which patent claim to test |
| Scores and ranking | Contacts, first emails for the top ten, objections and what to prove |
| Selection of the companies, and email drafts for 11 to 100 | Weights, and which accounts to explore in depth |

No language model runs inside the tool. Dates, parties and case numbers are copied from the API, so they cannot be made up along the way.

## How mistakes are avoided

- Every contact detail and company fact needs a source link, otherwise the program stops.
- Unknown facts give zero points and are shown as unknown.
- A written brief is tied to a specific case. It is not shown if a different case becomes the leading one.
- Automatic tests cover roles, duplicates, scoring, selection, rate limits and links.

## Try it yourself

Change a weight in `config.json` and run `python run.py` again. Saved answers are reused, so a second run on the same date takes seconds. The weights must add up to 100.
