# Lead logic evaluation, December 2026

> **Superseded in part, 2026-12-30.** The owner chose one list of $2k/month prospects, so
> the multi-queue design below (Call now / Ask first / Check budget / Small job / Parked)
> was not built. What was built is `retainer_fit()`; see `docs/obsidian-crm.md`.

Question: before adding tools, is the logic finding businesses that can pay about
$2,000 a month, and is it telling us what they really need?

**Answer: no on both counts.** The engine is careful about not inventing evidence, but
it never measures ability to pay, and it only knows one problem (missed calls and
intake). Obsidian then leads with website gaps, which is where the "needs a CMS / SEO"
feel comes from.

No scoring code was changed for this review.

## How this was tested

Made-up businesses were run through the real `check_website()`, `qualify_lead()`,
`assess_eligibility()` and `crm_sync.py`. The offline benchmark and self-check pass.
The live cache and the live Obsidian vault are on Hermes and were **not** available, so
this shows what the logic does, not how many real leads each problem has cost.

## The result that matters most

| Business (all contactable, site read) | Score | Tier |
|---|---|---|
| Solo bookkeeper, bad website, one phone | 54 | Warm |
| Same, plus a second number and "free estimate" | 58 | Warm |
| Roofer: 45 technicians, 60 trucks, 24/7, good website, **one** phone line | 23 | **Cold** |
| Same roofer with **two** phone lines | 51 | Warm |
| 30-person CPA firm, 3 offices, good website | 33 | **Cold** |
| Dental group, 3 locations, 25 staff, good website | 0 | **Cold** |
| Manufacturer, 80 staff, hiring a marketing coordinator and operations manager | 6 | **Cold** |
| Same manufacturer hiring a receptionist | 31 | **Cold** |

The solo bookkeeper outranks every one of them. Only Warm and Hot reach Obsidian, so
five of the six larger businesses never appear there.

## What is wrong

### 1. "Growth and budget" does not measure budget
It is built from trade, phone count and a short list of job titles. Headcount on the
page ("45 technicians") is matched as workload and the number is then discarded. A second
phone line is worth 28 points to the roofer: 8 for the line and 20 for "scale", which
is only checked when there are two phones or two domains. The code dropped the
two-domains test elsewhere because extra domains come from merged records, but it still
unlocks these 20 points.

### 2. A good website still counts against a business
A bad site earns up to 15 points and missing booking 6 to 10 more. That is the whole gap
between the solo bookkeeper (54) and the 30-person CPA firm (33). Businesses with
money tend to have decent websites, so this pushes the wrong way.

### 3. Good prospects are discarded
- **Not searched:** 26 trades only. No dental, med spa, medical, vet, manufacturing,
  distribution, logistics, hospitality, senior care or private schools.
- **Searched in the wrong proportion:** Handyman gets 7 queries per rotation. Restoration
  and general contracting get 3; pools, concrete and excavation get 1.
- **Zeroed:** businesses with only an email, only an 800 number, or a 619 number and no
  published local address go to "research" with a score of 0. An 800 number is, if
  anything, a sign of size.
- **Rejected:** local franchise owners such as a SERVPRO office. The code comments call
  this a judgment call.
- **Deleted:** Cold leads go after 7 days unseen. A full search rotation takes 5 to 6
  weekdays, which is 7 to 8 calendar days, so one can be deleted just before its search
  comes round again.

### 4. It hears only one kind of need
| Own-site job posting | Points |
|---|---|
| Receptionist | 25 |
| Marketing coordinator, operations manager | 0 |

Estimator, staff accountant, data analyst, sales rep, social media manager and project
coordinator are also ignored. Each one is a business announcing budget for something we
sell. The review search likewise covers slow responses only, not billing mistakes, missed
deadlines or lost paperwork.

### 5. The pitch names a tool gap, not the need
There are two pitch writers that disagree. For the same solo bookkeeper:
- Report: "your staff gets their time back for billable work"
- **Obsidian:** "no booking/chat system, no click-to-call, no contact page"

`build_pitch()` in `crm_sync.py` puts website gaps first, before the reason the business
scored. On good websites it falls back to "no analytics seen on homepage", which is not
a reason to call anyone. The report's pitches are better but are all about intake and
missed calls, including to the manufacturer.

### 6. Obsidian notes go out of date
Tested with a scratch vault:
- A lead that went from Warm 48 to Hot 80 kept "Score: 48 (Warm)" and its old pitch in
  the note body. Only the properties and evidence block updated.
- A lead that dropped to Cold **kept showing Hot 80**, because the sync skips anything
  no longer Warm or Hot.
- Notes say "score 3/10" for a check that is out of 5.

This affects any view of the Base sorted by tier, so fix it before judging lead quality
from Obsidian.

## The logic to move to

One score is answering four questions at once. Ask them separately:

| Question | Values | Rule |
|---|---|---|
| **Can they afford it?** | Strong / Some / Unknown / Likely too small | Headcount, trucks, locations, professional hiring, licences. Never trade or website quality |
| **What hurts?** | A named problem with its evidence, or Unknown | One per service area, not only intake |
| **What do we lead with?** | A service, chosen from the problem | A label. Never adds points |
| **Can we reach them?** | Phone / email / form / none | Email-only counts |

Then sort into queues instead of one cutoff:

| Queue | Rule |
|---|---|
| **Call now** | Can afford it, a problem was seen, reachable |
| **Ask first** | Can afford it, problem unknown. The queue missing today: open with questions, not a pitch |
| **Check budget** | Problem seen, budget unknown |
| **Small job** | Likely too small for a retainer. Keep for one-off projects |
| **Parked** | Neither known. Keep, do not delete |

**What $2,000 a month implies.** It is $24,000 a year. If a small business gives an outside
partner 2 to 3% of revenue, it needs about $0.8M to $1.2M in revenue. The percentage is an
assumption; replace it with real numbers from past clients.

## Order of work

1. **Obsidian sync:** one pitch writer, refresh the note body, update leads that drop, fix
   "/10". Changes no scores.
2. **Stop the losses:** accept email-only, stop zeroing 800 numbers, keep Cold leads longer.
3. **Affordability from pages already fetched:** headcount, trucks, locations, professional
   job titles. No new searches.
4. **Remove points for a bad website.** Keep it as a talking point.
5. **Problem and service matching** from a table.
6. **Swap searches, not add them:** trade Handyman and Carpet Cleaning queries for
   higher-budget trades.
7. **Then** new outside sources (tools 4 to 6 below).

Before step 3, label 40 real leads with `scripts/make-label-sheet.py`, adding "could they
pay $2k a month?". The current 53 benchmark labels were written by an agent, 11 of the 13
"good fit" ones are law, accounting or insurance, and none has own-site hiring evidence. Tuning
against them would repeat the present bias.

## Decision needed: what the business sells

`AGENTS.md` says North Web Pro "does not sell websites" and that scores must follow
operational drag. Websites, graphics, promo video and marketing are now listed as services,
so the rule and the offer disagree. Suggested wording: *operations are the retainer; websites,
marketing, video and voice are how the fix is delivered; website quality never adds points.*
That keeps the wider offer without ranking by who has the ugliest site.

---

# The ideal tools

Researched by a Sonnet sub-agent on 2026-12-30. Rechecked separately: the FMCSA count, the CSLB
insurance rule and the Google storage rule. The rest is the sub-agent's finding. Ranking is
judgement: most lead quality per hour of build time first.

| # | Tool | Question it answers | New data? | Passes when |
|---|---|---|---|---|
| 1 | **Affordability and service matcher** | Can they pay, and what do we lead with? | No | The 45-technician roofer beats the solo bookkeeper on affordability whatever its phone count; email-only firms survive |
| 2 | **Own-site facts reader** | What does the business say about its size and open jobs? | A few extra page reads | Reads "45 technicians" and "60 trucks"; ignores "serving 45 cities"; a cut-off page gives Unknown |
| 3 | **Call-outcome fields in Obsidian** | Was the tier right, and what did they really need? | Your notes | Fields survive a re-sync |
| 4 | **Roster seeder** | Which sizeable local businesses do we never search for? | Free public files | 20 sampled rows are real, local and not duplicates |
| 5 | **Contractor licence matcher (CSLB)** | Established firm, or declared solo? | Free, manual quarterly download | 50 hand-checked matches, none wrong |
| 6 | **Payroll and loan matcher (DOL 5500, SBA, OSHA)** | Is there a dated record of size or borrowing? | Free, large files | 30 hand-checked matches; drop any source matching under about 5% of leads |

The sub-agent ranked the call-outcome fields last. They are third here because they are cheap and
every threshold above is a guess until calls test it.

Every new fact is stored with its value, PRESENT / ABSENT / UNKNOWN, evidence link, date and how it
was matched. Large files load outside the 360-second crawl.

**Starting affordability rule (assumed, to be tested):** *Strong* = a record showing 10+ employees,
or two independent size facts. *Some* = one. Trade or phone count alone never exceeds *Some*, and
visible need never raises affordability.

## Sources worth using

| Source | Gives | Main trap |
|---|---|---|
| [FMCSA census](https://data.transportation.gov/resource/az4n-8mr2.json) | Trucks, drivers, phone, email. 88 active Temecula and Murrieta carriers have 5+ units | Self-reported; includes schools and agencies |
| [CSLB](https://www.cslb.ca.gov/onlineservices/dataportal/ContractorList) | Licence, age, classes, workers' comp | Concrete, HVAC, asbestos, roofing and tree firms must carry workers' comp [even with no employees](https://www.cslb.ca.gov/contractors/maintain_license/Workers_Compensation.aspx), so it proves nothing for them |
| [DOL 5500](https://www.dol.gov/agencies/ebsa/about-ebsa/our-activities/public-disclosure/foia/form-5500-datasets) | Retirement-plan participants, phone | Only firms with a filed plan; participants are not headcount |
| [SBA 7(a)/504](https://data.sba.gov/dataset/7a-504-foia) | Loan amount, jobs, date | Borrowing can mean growth or trouble |
| [OSHA](https://www.osha.gov/Establishment-Specific-Injury-and-Illness-Data) | Average employees | Mostly 20+ staff in listed industries; manual download |
| [Care facilities](https://data.ca.gov/dataset/community-care-licensing-facilities), [private schools](https://www.cde.ca.gov/ds/si/ps/) | Beds, enrolment, staff | Capacity is not revenue; care file may be old; many chains |

No roster was found for dental, med spa, vet, wineries, manufacturing or e-commerce. Those need
search queries, taken from low-budget trades.

## Matching the need to the service

| Seen | Possible problem | Lead with | Never claim |
|---|---|---|---|
| Fully read site with a broken mobile layout or no contact path | Losing enquiries | Website | "You need a CMS" |
| Google profile checked by eye: incomplete or unclaimed | Weak local visibility | Google Business Profile | Anything from search snippets |
| Long manual quote or intake form, no booking | Re-keying | AI-integrated website | That staff do re-key |
| Two or more unanswered-call complaints, or a receptionist posting | Phone capacity | AI voice | Missed calls from phone count alone |
| Bookkeeper, AR/AP or staff accountant posting | Finance workload | Accounting workflow | Messy books |
| Data analyst posting; several locations | Fragmented reporting | Data and reports | That reports are missing |
| Operations manager or dispatcher posting; large fleet | Coordination load | Operations management | Inefficiency |
| Marketing coordinator posting; ad tags | Marketing capacity | Marketing | That ads are running or wasted |
| Sales rep or estimator posting | Quoting or pipeline load | Sales process | Low sales |
| Inconsistent branding, checked by eye | Brand consistency | Graphics | Anything a crawler cannot see |
| Products shown, no video on a fully read site | Demonstration gap | Product video | That no video exists elsewhere |

Accounting, data and operations needs usually show only on a call. For those, public evidence
justifies the question, not the diagnosis. SEO/AEO is never a default label.

## Do not build

- **Google review-count tracking.** [Google's policy](https://developers.google.com/maps/documentation/places/web-service/policies)
  does not allow storing Places content; only the place ID may be kept. **The dormant Places adapter
  breaks this today:** it saves name, address, phone and website with a 90-day window. Fix it before
  adding a key.
- **Ad-library or Maps scrapers.** No permitted route was found for local US ads.
- **An SEO/AEO grader.** It recreates the generic-gap problem.
- **A revenue estimate.** It would look precise and be invented.

## Biggest doubt

Many small firms may appear in none of these files. The files were checked, but **not how many of our
leads they match**. Before building tools 5 and 6, look up about 100 current leads by hand and count
the hits.
