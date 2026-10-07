# Price Marketing Online Outreach Mode

## Goal

Shift ULTRON from mostly walk-in prospecting toward a repeatable online pipeline:

1. find local businesses from current public web evidence,
2. reject polished/low-fit prospects,
3. discover only public professional contact paths,
4. build one strong proofed teaser or media concept,
5. write a short personalized email,
6. place a deterministic Gmail draft request into `output/online_outreach_queue.json`,
7. stop at the existing approval boundary before sending,
8. after an observed send, queue follow-ups for day 3 and day 7,
9. suppress declines, bounces, clients, and do-not-contact records.

## Recommended daily volume

- Research up to 30 candidates.
- Keep only the best ~10 verified leads.
- Prepare up to 8 Gmail-ready drafts.
- After Riley reviews the batch, send no more than 10 new cold emails in that batch.

The point is quality and repetition, not blasting a giant list.

## Qualification standard

Use the existing Price Marketing Master Local Prospect Finder. The online lane adds one requirement: a usable public professional contact path must exist.

Do not treat "unknown" as a weakness. Do not target a business just because it is local. Skip businesses that already look polished across website, branding, Google, social, reviews, and conversion path unless a specific sellable gap is verified.

## Contact rules

Allowed:
- official business email on the business website,
- official contact form,
- business contact destination from the Google Business Profile,
- public business social contact button,
- a named owner/manager business email only when identity and role are independently verified.

Never guess email patterns or use private/personal contact data.

## Email format

Cold outreach should usually be 70-135 words.

Structure:
- one specific observation,
- one concrete opportunity,
- one sentence saying you already mocked up an example / audit,
- Price Marketing website,
- easy reply CTA.

Do not start by dumping pricing. Do not attach three giant files. Default to one proofed teaser or customer-facing concept.

## Gmail handoff

ULTRON local cannot directly invoke ChatGPT's Gmail connector. It should write deterministic draft payloads to:

`output/online_outreach_queue.json`

Each row contains the verified recipient, subject, body, source URL, prospect ID, fit reason, and any proofed attachment paths.

When Gmail is available, ChatGPT can turn those rows into Gmail drafts. Sending stays behind an operator batch approval so one bad scrape cannot spam a list.

## Commander prompt

Use:

> PRICE MARKETING ONLINE MODE. Every day, find up to 30 established local businesses in St. Petersburg / Pinellas County with real verified customer-facing marketing gaps and a public professional email/contact path. Skip polished businesses, chains, businesses already contacted, and anything with uncertain contact identity. Run the mandatory second-pass verification. Prepare up to 8 best prospects for online outreach: one proofed teaser/media asset, a 70-135 word personalized email, website link, source-backed contact path, and Gmail draft payload. Queue follow-ups for day 3 and day 7 only after an observed send. Research/build drafts automatically; never auto-send without my batch approval.

## Sender

Riley Price  
Price Marketing  
727-337-8964  
pricemarketing727@gmail.com  
https://rileyfinnprice.wixsite.com/price-marketing