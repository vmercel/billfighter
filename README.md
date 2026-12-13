# BillFighter

Find billing errors and fight insurance denials. Paste or upload a medical bill, an explanation of benefits (EOB) or a denial letter. A team of agents audits it, explains the denial codes, and drafts an appeal letter and a billing-dispute letter where warranted. Every rule a letter cites comes from a curated library of public sources, and a verifier blocks anything it cannot trace.

**Live app:** https://billfighter.streamlit.app

## Why it is useful
Medical bills regularly contain errors, and many denied claims are never appealed. BillFighter turns a confusing document into: a list of possible errors with dollar amounts, a plain-language explanation of each denial code, ready-to-edit letters, a phone script and a deadline checklist.

## Privacy by design
- Names you provide, SSNs, phone numbers, emails, birth dates, member/claim/account numbers and street addresses are redacted in code before any model sees the text.
- Letters contain `[YOUR NAME]`, `[MEMBER ID]`, `[CLAIM NUMBER]` placeholders that you fill in yourself.
- No document, letter or response is stored or cached. Only anonymous step traces and run metrics are kept.

## Agents
| Agent | Type | Job |
|---|---|---|
| Privacy guard | rules | redact identifiers, enforce limits |
| Extractor | cheap LLM | structure the document; values not literally in the text are dropped |
| Billing auditor | rules | duplicates, unbundled panels, multiple visit levels, arithmetic, emergency network status |
| Denial analyst | rules + CARC table | explain each claim adjustment code and the appeal approach |
| Rules retriever | RAG | pick relevant public rules from the knowledge base |
| Strategist | control | decide which letters to write: none, appeal, billing dispute, or both in parallel |
| Letter drafters | strong LLM | write each letter from verified facts and retrieved rules only |
| Verifier | rules | citations exist in the knowledge base, every amount and code appears in the document, denial codes addressed, no identifiers; can send a letter back for one revision |
| Packager | rules | letters, checklist, phone script, sources |

## Production features
Cheap/strong model routing, per-run and daily budgets, kill switch, token pacer for free-tier rate limits, step tracing with a live DAG, scorecards, offline tests with a mock LLM, ruff and GitHub Actions CI.

## Limits
Not legal or medical advice. Audit flags are possible errors to verify, not accusations. Medicare and Medicaid have separate appeal processes. Scanned images are not read (paste the text).

## Run locally
```
pip install -r requirements.txt
export GROQ_API_KEY=...   # omit for the mock LLM
streamlit run app.py
```
