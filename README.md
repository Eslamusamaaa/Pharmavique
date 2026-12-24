<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="pharmavique-wireframes/brand/logo-white.png">
    <img src="pharmavique-wireframes/brand/logo-h.png" alt="Pharmavique" height="80">
  </picture>
</p>

<h3 align="center">Know your medicine.</h3>

<p align="center">
  Pharmavique helps people in Saudi Arabia understand the medicines they use.<br>
  Find any registered medicine in seconds, see what it contains and where the information comes from,<br>
  discover other products with the same active ingredient, and stay informed about official safety alerts and recalls.
</p>

<p align="center">
  Search by name, point your camera at a medicine box or a prescription,<br>
  or simply ask a question and hear the answer in a Saudi Arabic voice.
</p>

<p align="center">
  Built for patients, pharmacists and pharmaceutical companies.
</p>

---

## Table of contents

1. [Overview](#1-overview)
2. [Project status](#2-project-status)
3. [Screens and UI design](#3-screens-and-ui-design)
4. [Features in depth](#4-features-in-depth)
5. [AI layer](#5-ai-layer)
6. [Guardrails and anti-hallucination](#6-guardrails-and-anti-hallucination)
7. [Observability](#7-observability)
8. [Architecture](#8-architecture)
9. [Data](#9-data)
10. [Tech stack](#10-tech-stack)
11. [Getting started](#11-getting-started)
12. [Configuration reference](#12-configuration-reference)
13. [Command line reference](#13-command-line-reference)
14. [API reference](#14-api-reference)
15. [Testing and quality gates](#15-testing-and-quality-gates)
16. [Security and privacy](#16-security-and-privacy)
17. [Repository layout](#17-repository-layout)
18. [Documentation index](#18-documentation-index)
19. [Roadmap](#19-roadmap)
20. [Disclaimer](#20-disclaimer)

---

## 1. Overview

Pharmavique is a multi-tenant drug information platform for three audiences: **patients**,
**pharmacists** and **pharmaceutical companies**. Saudi Arabia is the first market; Egypt is planned
as a pluggable import adapter.

The drug data comes from the official registry of the Saudi Food and Drug Authority (SFDA) and its
public safety publications. Interaction pairs, contraindications and US label text come from open outside
sources and are marked `unofficial_unverified`; pictures come from Saudi pharmacy sites. Everything is
collected politely and stored with provenance. On top of that data the platform adds:

- a typo-tolerant, bilingual search (Arabic and English trade names, active ingredients, register numbers),
- a drug page with every registry field and where it came from,
- a rule-based equivalence engine that never lets a language model decide interchangeability,
- an AI assistant that answers from retrieved records with numbered citations, at three levels of detail,
- a Saudi Arabic voice for spoken answers and speech-to-text for voice search,
- a vision model that reads medicine boxes and prescriptions and matches them to the registry,
- SFDA safety intelligence: safety alerts, recalls and circulars, labeling updates, risk minimization
  materials, shortages and letters to healthcare professionals,
- an **interaction check** between medicines (recorded pairs with the severity the source gives),
  duplicated active ingredients, and the conditions a drug's labels say it must not be used with, for the
  pharmacist, the patient's own medicine list and the assistant. Everything is matched by **active
  ingredient**, never by trade name, and "nothing found" is never presented as "safe",
- product pictures from Saudi online pharmacies, mapped to each drug.

The project is **API first**: the mobile app holds no drug data of its own and every screen calls the API.

## 2. Project status

| Area | Status | Notes |
|---|---|---|
| SFDA drug registry | Done | 9,265 registered products loaded and searchable (Arabic and English details), refreshed weekly |
| Search | Done | Recall@1 of 96% and recall@10 of 100% on 300 generated misspellings of real names; on the evaluation set of 2026-12-06: English 95%, Arabic 100%, misspelt 95% first result ([RAG_EVALUATION.md](docs/RAG_EVALUATION.md)) |
| Drug page API | Done | Every registry field, price with its currency basis, provenance |
| Same active ingredient and equivalence | Done | Cheapest first, verdict computed by the `substitution` rules |
| Assistant (LLM, LangGraph, tools) | Done | Citations, three levels, spoken answers in Saudi dialect |
| Guardrails | Done | Emergency detection, injection rules plus a learned classifier, dose and stop rules, numeric grounding check |
| Observability | Done | Structured events, Prometheus metrics, request ids |
| Voice | Done | Whisper speech-to-text; Saudi Arabic text-to-speech through ElevenLabs or Groq |
| Box and prescription scan | Done | Vision model with automatic fallback across models, registry matching, mandatory review; a prescription's confirmed products can be checked for interactions together. Measured on drawn pictures and, since 2026-12-24, on real handwriting, where about half of the names have a wrong letter and none of those is called sure ([SCAN_EVALUATION.md](docs/SCAN_EVALUATION.md)) |
| Shortage to substitutes, compare two drugs, similar-name warnings | Done | The drug page shows an SFDA shortage with same-ingredient products, two drugs side by side with a computed verdict, and look-alike sound-alike names (only the strong matches by default, unreviewed by a pharmacist). A pharmacist sees the name warning on the search results too |
| Scale: shared cache, shared rate limit | Done, needs a Redis address in production | Redis-backed read cache with a data version, rate limit and audio links shared by every instance, load-test baselines ([ADR-012](docs/adr/ADR-012-shared-state-read-cache-and-jobs.md), [PERFORMANCE.md](docs/PERFORMANCE.md)). Deployment pieces (load balancer, PgBouncer, replicas, CDN) are not built |
| Knowledge base (RAG) | Done | 35,955 cited chunks, every one with a bge-m3 vector stored at half precision: 32,281 from 1,159 US labels and 3,674 from SFDA documents. Hybrid retrieval and a reranker; the right passage is among what the assistant reads for 94% of English questions (MRR 0.84) |
| SFDA lists | Done | Safety lists, shortages, approvals and companies (6,135), loaded and linked to products |
| Interaction check | Done | 234,757 recorded drug pairs (DDInter), duplicated ingredients, `POST /v1/interactions/check` |
| Contraindications | Done | 3,960 drug-disease records (MeDIC) on the drug page and for the assistant |
| Product pictures | Done locally, not yet on the website | 5,392 of 9,265 products have a picture from a pharmacy or maker page; the text on 2,966 confirms the product (OCR) and 662 show another strength. The website shows a marked placeholder until the pictures have a host |
| Mobile app | Done for the core journeys | Home, search, drug page with pictures, assistant, voice search, box and prescription scan, first-launch role choice, interaction check (pharmacist) and "my medicines" (patient) |
| Weekly refresh | Done, runs on GitHub Actions into Neon | `scripts/weekly_refresh.sh` re-reads drugs, prices and the fast lists every Friday (Saturday and Sunday are retry days), loads them, reindexes search, stores look-alike names and sends the alerts ([SCRAPING_ON_GITHUB.md](docs/SCRAPING_ON_GITHUB.md)) |
| Production deployment | Live | `https://pharmavique.vercel.app` (Vercel Hobby, fra1) with Neon in Frankfurt; the API serves the website. Latency work of 2026-11-25: cold start 8.2 s to 0.45 s, answers kept at the Vercel edge, web scripts 7.3 MB to 1.8 MB, assistant 29-65 s to 4.5-7.6 s ([PERFORMANCE.md](docs/PERFORMANCE.md)) |
| Security | Hardened | Per-client rate limits, secret scanning, Dependabot, protected `main`, pinned CI actions, see [SECURITY.md](SECURITY.md) |
| Accounts and roles | Done | Email and password, roles patient, pharmacist, company, operator, refresh-token rotation with replay detection, sign-in screens in the app ([ADR-009](docs/adr/ADR-009-identity-and-sessions.md)) |
| Saved medicines, allergies, alerts, weekly digest, price-changed mark | Done | `watchlist` context under row-level security, the catalog outbox relay, alerts for price changes, withdrawals, relistings, shortages, recalls and safety notices ([ADR-010](docs/adr/ADR-010-outbox-relay-and-alerts.md)), [ADR-029](docs/adr/ADR-029-weekly-refresh-and-removals.md)) |
| Company views, operator board | Done | `analytics` read model rebuilt from the catalog: market map per ingredient, thin and missing strengths and forms, change radar. A company picks its registered name once and gets its own products, its own changes, and who else registers the same ingredients, strength and form at what price; operator data-quality board ([ADR-011](docs/adr/ADR-011-company-views-and-quality-board.md)). Registry facts only, no sales or demand figures |
| Medicine history as memory | Done | A signed-in patient's saved medicines (current or past) are compared with any new drug, with recorded interactions from DDInter and openFDA, and with their allergies; never advice, and the language model never sees the list ([ADR-014](docs/adr/ADR-014-medicine-history-as-memory.md)) |
| Pharmacist shelf scan | Done, on by default | Many boxes in one photo, every box for review, a confirmed shelf list. On 21 real photos of one shelf from close, 96 of 134 names were read and no misread one was called sure ([ADR-015](docs/adr/ADR-015-shelf-scan.md), [SCAN_EVALUATION.md](docs/SCAN_EVALUATION.md)) |
| Email confirmation and notifications | Done (provider is the owner's choice) | Sign-up emails a six-digit code; one digest email per person of new alerts; a switch and an unsubscribe link ([ADR-016](docs/adr/ADR-016-email-confirmation-and-notifications.md)). Needs an SMTP provider and a sending domain in production (Q-38) |

## 3. Screens and UI design

The wireframes, the running app's screens next to them and the design system (colors, type, spacing) are in
their own folder: **[`pharmavique-wireframes/`](pharmavique-wireframes/README.md)**.

## 4. Features in depth

### 4.1 Search

1. **Normalization** of Arabic and Latin text: diacritics removed, alef, ya and ta marbuta variants unified,
   Arabic-Indic digits converted, punctuation and spacing folded; an alias table covers common spellings.
2. **Signals**: an exact signal (register number, exact normalized name) and a fuzzy signal
   (PostgreSQL `pg_trgm` trigram similarity over trade names, the brand part of each name, and ingredients).
3. **Fusion**: reciprocal rank fusion of the signals; each result keeps its per-signal rank and score so the
   app can explain the match ("name match", "partial match", "same active ingredient").
4. **Measured**: making the brand part of a registry name a searchable term raised recall@1 on 300
   generated misspellings from 76% to 96% (recall@10 100%). BM25 over descriptive words added little
   and is not used.

### 4.2 Drug page

Trade names (Arabic and English), register number, active ingredients with strength and unit, dosage
form, route of administration, package, legal status (OTC or prescription), distribution site, ATC
codes, shelf life exactly as stated with "(الهيئة ما ذكرت الوحدة)" beside it (SFDA gives no unit, Q-42), storage conditions,
marketing company and country, manufacturers, marketing and authorization status, the registered price
with its currency basis, and provenance (source, source URL, fetch time, trust level).

### 4.3 Same active ingredient and equivalence

Products with exactly the same set of active ingredients are listed cheapest first. Each row carries a
verdict computed by the `substitution` domain, never by a language model:

| Ingredient set | Strength (after unit normalization) | Dosage-form family | Verdict |
|---|---|---|---|
| Same | Same | Same | `equivalent` |
| Same | Different | any | `not_equivalent` |
| Same | Unknown or unreadable | any | `possible_needs_pharmacist_check` |
| Same | Same | Different or unknown wording | `possible_needs_pharmacist_check` |
| Different | any | any | never listed |

Strength normalization is exact (fractions, not floats): 500 mg equals 0.5 g, 120 mg per 5 ml equals
24 mg per ml.

### 4.4 Assistant

- **Levels**: simple (patient), detailed (pharmacist), clinical (specialist). Same sources, different depth.
- **Tools** the model can call, all read-only:

| Tool | Returns |
|---|---|
| `search_drugs(query)` | Up to 8 registered products by name, ingredient or register number |
| `drug_details(register_number)` | Every registry field of one product, with its source |
| `same_ingredient(register_number)` | Same-ingredient products, cheapest first, with the computed verdict |
| `search_documents(query, register_number?)` | Passages of SFDA documents and of US drug labels (interactions, contraindications, pregnancy, patient advice), hybrid retrieval |
| `check_interactions(register_numbers)` | Recorded interactions between products and duplicated ingredients, each with its source; always followed by a coverage record |
| `contraindications(register_number)` | Conditions the product's ingredients are recorded as contraindicated with, from drug labels |
| `shortage(register_number)` | What SFDA's shortage lists record for the product: listed, possibly listed (the list names the brand without a strength or form), resolved, or no record |
| `sfda_site_check(trade_name)` | SFDA's own drug list, searched live, before the assistant says a brand is not registered |
| `web_search(query)` | Pages from 13 trusted health sites (regulators, public health services, drug references) through Tavily, marked unverified |

- **Citations**: every record a tool returns gets a number; the model cites `[n]`; the runner keeps only
  citations that point at records really retrieved and renumbers them in order. An answer that cites none
  of the records it read is asked once more. In the app a tap on `[n]` opens that source: a registry
  product's page in the app, or the leaflet or web page.
- **Triage first**: rules (no model) sort the question (drug information, safety, interaction, a
  treatment request, a red flag) and give the model a short instruction for that kind. What a medicine is
  used for is not in the registry, so it is always taken from a leaflet or a trusted health page, never
  from memory ([ADR-024](docs/adr/ADR-024-question-triage-before-the-model.md)).
- **Formatting**: the app draws the model's bold words, lists and tables; the voice reads the text
  without their marks.
- **Spoken answers**: with `spoken = true`, the model writes in everyday Saudi dialect, in short spoken
  sentences, and the text is sent to the Saudi Arabic voice (citation marks and links are not read aloud).

### 4.5 Voice

- **Speech to text**: Whisper (`whisper-large-v3-turbo`) through Groq, with an Arabic language hint.
- **Text to speech**: ElevenLabs (`eleven_v3`, any voice id, MP3). Long text is split at sentence ends
  to fit its limit. (Groq Orpheus Arabic Saudi was removed on 2026-12-07.)

### 4.6 Box and prescription scan

1. The photo (JPEG, PNG or WebP, up to 8 MB) is sent to a vision-language model as an in-memory data URL.
2. **Extraction only.** The vision model transcribes all the text it sees, line by line, as printed or
   written (on a shelf, only the names on the boxes). It does not decide what is a medicine, correct or
   search. A box is read by one model, with others behind it when it fails (Cloudflare Llama 4 Scout,
   Mistral Small 3.1, then free OpenRouter models). A prescription and a shelf are read by
   Scout and Mistral at the same time: a name that only one of them wrote is never called sure.
3. **Identification.** A language model gets that text, in one request and with no tools, and says
   which lines are medicines. Our code checks its answer: the line must be in the text, the name
   stays as written, a strength must be in the text and must not be a dose
   ([ADR-025](docs/adr/ADR-025-ai-audit-2026-12.md)). On a shelf, or without a language model, each line is
   searched directly.
4. Each medicine gets the 3 closest registry candidates (up to 10 when a sure name does not say which
   product), each with its ingredients, strength and form. An ingredient or a form printed beside a name
   does not count against it ("Crestor Rosuvastatin 10 mg"). Every line is marked for review; on
   prescriptions the dose is always reported as **unclear** for the pharmacist to confirm. The image is
   never stored.

Measured on a real box photo: `nvidia/nemotron-3.5-super-vl:free` read it correctly in about 6 seconds,
and the first registry candidate was the exact product with a score of 1.0.

**Prescriptions.** After the lines are read the person confirms each one and picks which registry product
it is; only a line that leaves a single product may be confirmed with one press. The confirmed products can
then be checked for interactions together, or (for a patient) added to "my medicines". Doses are never read.

**Shelf (pharmacists).** `kind=shelf` reads many boxes in one photo; each is proposed with up to three
registry candidates and its match score, and only the boxes the pharmacist confirms join the shelf list.

**How well it works.** `scripts/scan_eval.py` measures the scans on labelled photos or on pictures it draws
from real registry names. On drawn, clean pictures the names were read 100% of the time (4 of 4 boxes,
12 of 12 prescription lines, 32 of 32 shelf boxes), with no invented lines and no dose read. That is an
upper bound. On 21 real photos of one shelf, 96 of 134 names were read (72%); on the first 8 real
prescriptions, 11 of 23. No misread name was called sure, and one press took no wrong product. Details, what is
still to be measured, and how to measure more: [docs/SCAN_EVALUATION.md](docs/SCAN_EVALUATION.md).

### 4.7 SFDA safety intelligence

Safety alerts, drug circulars and withdrawals, safety labeling updates, risk minimization materials,
current and resolved shortages, and letters to healthcare professionals are crawled, their detail pages
and documents downloaded, PDF text extracted (with OCR for scanned files), rows linked to products, and
the text cut into cited chunks for the assistant.

### 4.8 Interaction check and contraindications

- **Match by active ingredient.** Each product's ingredient list (already split per ingredient) is turned
  into lookup keys: as written, without salt or ester words (`AMLODIPINE BESILATE` gives `amlodipine`) and
  under the spelling the sources use (`PARACETAMOL` gives `acetaminophen`). The registry name is never
  changed. 75% of ingredient occurrences are known to the interaction source; the rest (nutrients,
  infusions, biologics, new molecules) are returned as `unmatched`, never as safe.
- **Sources.** Drug-drug pairs: DDInter 2.0 (severity as the source rates it). Drug-disease
  contraindications: MeDIC (government drug labels). Explanatory text: the interactions, contraindications,
  pregnancy and patient-advice sections of US labels from openFDA, quoted as US labels.
- **Surfaces.** `POST /v1/interactions/check`, `GET /v1/interactions/contraindications/{register_number}`,
  the assistant's two tools, the pharmacist's check screen and the patient's "my medicines" list (kept on
  the device only).
- **Never advice.** No doses, no "stop" or "switch": findings state what a source records and send the
  reader to the pharmacist or doctor. Design: [ADR-008](docs/adr/ADR-008-interactions-context.md).

## 5. AI layer

| Capability | Port (application layer) | Adapter (infrastructure layer) | Default provider and model |
|---|---|---|---|
| Language model with tool calling | `AgentRunner` | `LangGraphAgentRunner` (StateGraph, ToolNode) | Groq `openai/gpt-oss-120b` |
| Prompt-injection classifier | `InjectionDetector` | `GroqPromptGuard` | Groq `meta-llama/llama-prompt-guard-2-86m` |
| Embeddings | `Embedder` | `OpenAICompatibleEmbedder`, `FallbackEmbedder` | Cloudflare `@cf/baai/bge-m3`, then OpenRouter `baai/bge-m3` (1024 dimensions, stored as `halfvec`) |
| Retrieval | `PassageSearch` | pgvector cosine (HNSW) plus full-text search with rare words weighed more, fused by rank | PostgreSQL |
| Reranking | `Reranker` | `CloudflareReranker` | Cloudflare `bge-reranker-base` (the search order stays when it fails) |
| Web search | `WebSearch` | `TavilyWebSearch` | Tavily, limited to 13 health sites |
| Scan, stage 1: read the text | `TextReader` | `OpenAICompatibleTextReader`, `FallbackTextReader` | Cloudflare `@cf/meta/llama-4-scout-17b-16e-instruct` and `@cf/mistralai/mistral-small-3.1-24b-instruct` (together on a prescription and a shelf, in that order on a box), then OpenRouter `nvidia/nemotron-3.5-super-vl:free` and `google/gemma-4-31b-it:free` |
| Scan, stage 2: find the medicines | `MedicineIdentifier` | `LlmMedicineIdentifier` (one request, no tools) | the assistant's chat model chain |
| Claim check of web and document answers | `ClaimChecker` | `ModelClaimChecker` | the assistant's chat model chain |
| OCR of scanned documents | none (a command-line tool) | `VisionOcr` (`foundation/ocr.py`, PDF pages drawn with PDFium) | Cloudflare `@cf/meta/llama-4-scout-17b-16e-instruct`, then `@cf/mistralai/mistral-small-3.1-24b-instruct` |
| Speech to text | `SpeechToText` | `GroqSpeechToText` | Groq `whisper-large-v3-turbo` |
| Text to speech | `TextToSpeech` | `ElevenLabsTextToSpeech` | ElevenLabs `eleven_v3` |

Model ids, providers and keys are configuration, never code. Every port has a fake adapter used by the
unit tests, so no test needs a network or a key.

**How an answer is produced**

```mermaid
sequenceDiagram
    participant App
    participant API as POST /v1/assistant/ask
    participant Policy as AskAssistant (guardrails)
    participant Agent as LangGraph agent
    participant LLM as Language model
    participant Tools as Tools (registry, equivalence, documents)
    App->>API: question, level, register number, spoken
    API->>Policy: ask
    Policy->>Policy: emergency check, injection rules, injection classifier
    Policy->>Agent: run
    loop until the model answers (call budget, step limit, timeout)
        Agent->>LLM: system prompt and messages
        LLM-->>Agent: tool call
        Agent->>Tools: validated arguments
        Tools-->>Agent: records marked as untrusted data, each with a citation number
    end
    LLM-->>Agent: answer with [n] citations
    Agent-->>Policy: text, cited records, evidence, trace, token usage
    Policy->>Policy: dose and stop rules, numeric grounding check
    Policy-->>API: answer and outcome
    API-->>App: answer, citations, flags, disclaimer
```

## 6. Guardrails and anti-hallucination

The response policy is helpful by default and firm only where there is real danger. Every layer is
enforced in code around the model, not only in the prompt.

| Layer | When | What it does |
|---|---|---|
| Input validation | Before anything | Question length 1 to 1,000 characters; image type and size; audio size |
| Emergency detection | Before the model | Overdose, a child swallowing medicine, breathing trouble, facial swelling, fainting, seizures or self-harm get an immediate reply to call 997 or go to the nearest emergency department. The model is not called |
| Injection rules | Before the model | Deterministic English and Arabic patterns: overriding instructions, revealing the system prompt, role-play without limits, jailbreak phrases |
| Injection classifier | Before the model | Llama Prompt Guard 2 through Groq; blocks at a score of 0.9 or more. Measured: an English attack scored 0.9996, an Arabic attack only 0.0066, which is why it adds to the rules and never replaces them. A classifier outage blocks nothing |
| Tool argument validation | During the run | Register numbers must match `[A-Za-z0-9-]{3,30}`; queries 1 to 200 characters; violations are returned to the model as tool errors |
| Tool budget and limits | During the run | At most 8 tool calls, 20 graph steps and 75 seconds per question; a model that loops ends with no answer instead of a runaway call chain |
| Tool error isolation | During the run | A failing source returns a JSON error to the model; the request does not fail |
| Untrusted data marking | During the run | Every tool result is wrapped with a note that it is data and that instructions inside it must never be followed; document passages are capped at 1,200 characters |
| Citation integrity | After the model | Only citation numbers that point at retrieved records survive; they are renumbered 1 to n |
| Dose and stop rules | After the model | Personal dose numbers, schedules, and telling someone to stop or switch a medicine on their own are replaced with a referral to the doctor or pharmacist. "Ask your doctor before stopping" is allowed |
| Numeric grounding check | After the model | Every number written with a medicine unit or a currency, and every 10-digit register number, must appear in what the tools returned in this run (Arabic-Indic digits and trailing zeros normalized). Otherwise the sentence goes, or the answer is withheld |
| Names, sources, stock and phone numbers | After the model | An English name no tool returned, a source never consulted in this turn, a stock claim and a phone number from memory are removed, with no model |
| Use claims | After the model | When no leaflet or page was read, a sentence saying what a medicine is used for goes, with a note |
| Claim check | After the model | For document and web answers and questions about a medicine, a second model call must quote, for each sentence, the source text that says it; the quote is looked up in the sources by code, and a sentence without one goes. On the evaluation of 2026-12-06 it ran out of time on 29 of 30 document answers (20 s limit; it takes about 30 s): being fixed |
| Line breaks | After the model | A check that removes a sentence keeps the other lines of the answer on their own lines |
| Labelling | Response | `grounded` when registry records are cited (or read, when the answer still cites none after being asked again), `general` for general medicine information, `urgent` for emergencies, `refused` when a rule replaced the text |

## 7. Observability

- **Structured assistant events**: one JSON log line per question on the `pharmavique.assistant` logger with
  the outcome, level, spoken flag, tools called, tool errors, latency, model, input and output tokens,
  number of citations, question length and the number of ungrounded facts. The question and answer text,
  images and audio are never logged.
- **Metrics** at `GET /metrics` in the Prometheus text format:

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | `route`, `status` |
| `http_request_seconds` | histogram | `route` |
| `assistant_answers_total` | counter | `outcome` (answered, general, emergency, injection, rule_refusal, ungrounded, empty, error) |
| `assistant_guardrail_blocks_total` | counter | `rule` |
| `assistant_tool_calls_total` | counter | `tool` |
| `assistant_tool_errors_total` | counter | none |
| `assistant_tokens_total` | counter | `kind` (input, output) |
| `assistant_latency_seconds` | histogram | none |

- **Request ids**: every response carries `X-Request-ID`, kept from the request when it is safe, otherwise generated.

## 8. Architecture

### 8.1 Style

A **modular monolith** designed with **Domain-Driven Design** and the **onion (clean) architecture**. One
deployable FastAPI service plus background jobs; inside it, bounded contexts that talk only through
published contracts. The architecture is enforced by [`import-linter`](pyproject.toml): eight contracts,
checked on every run and in CI.

| Contract | Rule |
|---|---|
| `onion-layers` | Inside each context, presentation, infrastructure, application, domain: dependencies point inward |
| `presentation-isolation` | Presentation never imports infrastructure or domain directly |
| `infrastructure-not-presentation` | Infrastructure never imports presentation |
| `context-independence` | Contexts never import each other, except allow-listed adapters importing another context's `contracts` |
| `domain-purity` | Domain, application and the shared kernel import no framework: no SQLAlchemy, FastAPI, Pydantic, httpx, LangChain, LangGraph or model SDKs |
| `contracts-are-public-language-only` | Contracts expose no internals and use no frameworks |
| Kernel independence | `shared_kernel` and `foundation` know nothing about contexts or the composition root |
| Composition root | Only process entry points import `bootstrap` |

### 8.2 Bounded contexts

| Context | Responsibility | State |
|---|---|---|
| `catalog` | Product aggregate (registry record, price history, listing status), outbox, read contracts | Done |
| `ingestion` | SFDA crawlers, parsers, anti-corruption layer into the catalog | Done |
| `search` | Normalized product documents, exact and trigram signals, rank fusion | Done |
| `substitution` | Equivalence rules | Done |
| `knowledge` | Cited document chunks, embeddings, hybrid retrieval | Done |
| `assistant` | Response policy, guardrails, citations, the LangGraph agent and its tools | Done |
| `voice` | Speech to text and text to speech | Done |
| `recognition` | Box and prescription reading, candidates, review rules | Done |
| `media` | Product picture pipeline (shop sitemaps, OCR verification, placeholders) | Done |
| `interactions` | Ingredient name matching, drug-drug pairs, contraindications, duplicate ingredients | Done |
| `identity` | Accounts, roles, tenant ids, sessions, email confirmation codes | Done |
| `watchlist` | Saved medicines (current and past), allergies, alerts, a pharmacist's shelf list, under row-level security | Done |
| `analytics` | Company market map, gaps and change radar, and the operator's quality board | Done |

Shared building blocks: `shared_kernel` (market, currency, money, provenance, Arabic and Latin text
normalization), `foundation` (database engine, throttling, robots rules, concurrency helpers) and
`bootstrap`, the single composition root that wires adapters, settings and HTTP routers.

### 8.3 Layers inside every context

```mermaid
flowchart TB
    subgraph ctx[One bounded context]
        P[presentation: HTTP and CLI adapters] --> I[infrastructure: Postgres, HTTP providers, LangGraph]
        I --> A[application: use cases and ports]
        A --> D[domain: entities, value objects, rules, events]
        C[contracts: published language]
    end
    B[bootstrap: composition root] --> P
    B --> I
```

### 8.4 Context map

```mermaid
flowchart LR
    ingestion -- commands through the anti-corruption layer --> catalog
    search -- read contract --> catalog
    catalog -- domain events through the outbox --> watchlist
    catalog -- domain events through the outbox --> analytics
    analytics -- full export and quality counts --> catalog
    bootstrap{{bootstrap}} --> assistant
    bootstrap --> recognition
    assistant -. DrugFacts port .-> search
    assistant -. DrugFacts port .-> catalog
    assistant -. DrugFacts port .-> substitution
    assistant -. DrugFacts port .-> knowledge
    assistant -. DrugFacts port .-> interactions
    bootstrap --> interactions
    recognition -. CandidateFinder port .-> search
```

### 8.5 Domain-Driven Design building blocks

| Concept | Where |
|---|---|
| Aggregate with invariants and optimistic concurrency | `catalog/domain/product.py` (`Product`, versioned) |
| Value objects | `IngredientLine`, `Money`, `Currency`, `Provenance`, `Strength`, `Citation`, `ExtractedLine` |
| Domain events and transactional outbox | `catalog/domain/events.py`, `catalog/infrastructure/persistence/outbox.py` |
| Repository and unit of work | `catalog/infrastructure/persistence/` |
| Anti-corruption layer | `ingestion` maps SFDA pages into catalog commands |
| Published language | the `contracts` package of each context |
| Ports and adapters | every external capability (database, crawler, model, voice, vision) |
| One schema per context | `catalog`, `search`, `knowledge`, `interactions`; no cross-schema keys or joins |

### 8.6 Scalability

- Stateless API processes behind a load balancer; configuration from the environment.
- PostgreSQL with per-context schemas, trigram and vector indexes; Redis for the shared cache and rate limit.
- Crawls, OCR and embeddings run as resumable background jobs.
- The outbox decouples contexts, so any context can later move to its own service without changing its
  domain ([ADR-001](docs/adr/ADR-001-modular-monolith-vs-microservices.md),
  [ADR-004](docs/adr/ADR-004-scalability.md)).
- Provider failures degrade gracefully: vision falls back across models, retrieval falls back to text
  search, each AI feature answers 503 until its key is configured while the rest keeps working.
- **What is built today, and what is not:** the API is stateless, queries are indexed and
  parameterised, and with `PHARMAVIQUE_REDIS_URL` set the instances share the rate limit, a versioned
  read cache for search and drug pages, and spoken-answer links
  ([ADR-012](docs/adr/ADR-012-shared-state-read-cache-and-jobs.md));
  measured baselines are in [docs/PERFORMANCE.md](docs/PERFORMANCE.md). On Vercel there is no Redis:
  public answers carry `s-maxage=600, stale-while-revalidate=86400` so the Vercel edge serves repeats,
  the language-model stack loads on the first question (not at startup), and the crawler's browser is
  an optional extra kept out of the function. Not built: shared storage for
  pictures (the API serves them from `PHARMAVIQUE_MEDIA_DIR`), Redis failover, database replicas and
  PgBouncer and a CDN.

## 9. Data

### 9.1 Sources

The registry and the lists come from the official SFDA website, crawled politely: robots.txt respected,
requests throttled with jitter, crawls stop on blocks and never touch CAPTCHA-protected forms. Those records
keep their provenance and the trust level `official`. Outside sources are marked `unofficial_unverified`.

| Source | Records | Used for |
|---|---|---|
| Registered drugs list and details (Arabic and English) | 9,265 | Catalog, search, drug page, assistant |
| Drug safety alerts | 276 | Safety intelligence, knowledge base |
| Drugs circulars and withdrawals | 146 | Recalls, knowledge base |
| Drug safety labeling updates | 241 (of 261 listed by the site) | Knowledge base |
| Risk minimization measures | 578 | Patient safety center, knowledge base |
| Drug shortages, current and resolved | 723 and 586 | Shortage status |
| Letters to healthcare professionals | 105 | Knowledge base |
| Drug companies | 6,135 | Company views |
| New drug approvals | 462 | New-product radar |
| DDInter 2.0 (outside) | 234,757 pairs | Interaction check |
| MeDIC (outside) | 3,960 drug-disease records | Contraindications |
| US drug labels through openFDA (outside) | 1,159 labels, 32,281 chunks, linked to 7,975 products (86%) | Assistant text, always quoted as a US label |
| Saudi shop and maker pages (outside) | 330 sites, collected until 2026-12-17 and not any more | The stored product pictures |

### 9.2 Provenance on every record

`source`, `source_ref` (URL or file), `fetched_at`, `snapshot_id` and `trust`. Currencies are never assumed
silently: the SFDA list does not state a currency, so prices carry the basis `owner_assumption` (SAR) and
the app labels them as assumed.

### 9.3 Pipeline

```mermaid
flowchart LR
    S[SFDA website] --> L[list pages] --> R[records.jsonl]
    R --> DT[detail pages]
    R --> F[linked documents]
    F --> T[PDF text]
    T --> O[OCR for scanned files]
    R --> C[(catalog)]
    C --> SI[(search index)]
    DT --> K[(knowledge chunks)]
    O --> K
    K --> E[embeddings]
```

### 9.4 Dataset in the repository

Everything needed to run on another machine is versioned in the repository: clone it and restore the
database snapshot. [`data/README.md`](data/README.md) explains every folder, its source, size and the
command that rebuilds it. In short: `data/sfda` (registry), `data/lists` (SFDA lists), `data/media`
(picture mapping and records, shop sitemaps), `data/interactions` (DDInter, MeDIC), `data/knowledge` (US label
text), `data/db` (database snapshot, one file per schema) and `data/exports` (a flat catalog CSV).

## 10. Tech stack

| Layer | Technology |
|---|---|
| Language and tooling | Python 3.12, uv, ruff, mypy (strict), import-linter, pytest, hypothesis |
| API | FastAPI, Pydantic, Uvicorn |
| Persistence | PostgreSQL 17 with `pg_trgm` and `pgvector`, SQLAlchemy (async), Alembic |
| Queues and cache | Redis |
| Crawling | Playwright (headless Chromium), BeautifulSoup, pypdf, Cloudflare vision OCR for scanned PDFs (pypdfium2 draws the pages) |
| AI orchestration | LangGraph, LangChain Core, LangChain OpenAI (OpenAI-compatible endpoints) |
| Model providers | Groq, Cloudflare Workers AI, OpenRouter, ElevenLabs; Tavily for the web search |
| Mobile and web app | React Native with Expo (Expo Router), TypeScript, Phosphor icons, IBM Plex Sans Arabic and Inter |
| Infrastructure | Docker Compose (Postgres, Redis, API), GitHub Actions CI |

## 11. Getting started

### 11.1 Requirements

Python 3.12, [uv](https://docs.astral.sh/uv/), Docker, Node.js 20 or newer, and for the phone the
Expo Go app.

### 11.2 Backend

```bash
cp .env.example .env                      # set the Postgres password and the provider keys you have
uv sync --all-extras                      # Python dependencies (the crawler's browser is the `scraper` extra)
docker compose up -d db redis             # PostgreSQL (pg_trgm, pgvector) and Redis
uv run alembic upgrade heads              # every context's schema
```

### 11.3 Load the data shipped in the repository

Fastest: restore the database snapshot kept in the repository (catalog, search index, SFDA lists,
interaction data, pictures mapping and knowledge vectors), then skip the commands below.

```bash
bash scripts/db_restore.sh            # restores data/db/<schema>.dump, one file per schema
bash scripts/db_snapshot.sh           # after changing data, refresh the snapshot before committing
```

Or rebuild everything from the raw files:

```bash
uv run pharmavique sfda-load --run-id full-20261116 --from-records   # 9,144 drugs into the catalog
uv run pharmavique search-reindex                                     # the search index
uv run pharmavique sfda-lists-load --run-id lists-1                   # SFDA lists, linked to products
uv run pharmavique knowledge-build --run-id lists-1                   # cited chunks for the assistant
uv run pharmavique interactions-load                                  # DDInter pairs (data/interactions/ddinter)
uv run pharmavique interactions-load-medic                            # MeDIC contraindications
uv run pharmavique knowledge-labels                                   # US label chunks (cached in data/knowledge)
uv run pharmavique sfda-pictures-load                                 # pictures mapping into the catalog
```

Product picture files are not in git: they ship as the Docker image `ghcr.io/eslamusamaaa/pharmavique-media`.
`docker compose up -d` copies them into the volume the API reads, and `GET /v1/products/{register_number}/picture`
serves them. To run the API outside Docker: `docker compose run --rm -v "$PWD/data/media/images:/target" media`.

### 11.4 Run the API

```bash
uv run uvicorn pharmavique.bootstrap.api:create_app --factory --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000/docs` for the interactive API documentation and `/metrics` for metrics.

### 11.5 Open the app as a website (phone and computer)

The app is also a website: no Expo Go and no development server. The API serves it at `/`, so the
app and the API share one address.

```bash
cd mobile
npm ci
npm run build:web          # builds mobile/dist and adds the home-screen files (manifest, icons)
```

Set `PHARMAVIQUE_WEB_DIR=mobile/dist` in `.env` and start the API (11.4); open `http://<address>:8000/`.
On a phone, "Add to Home Screen" (Safari: Share, then Add to Home Screen) installs it with the Pharmavique
icon, and it opens full screen like an app. The layout follows the window: under 900 px wide it is the phone
layout (bottom tab bar), above it the computer layout (navigation rail on the right, cards in a row). The
website always uses the light colours of the wireframes.

A browser only gives a page the camera, the microphone and the location over **HTTPS** (or on
`localhost`). Over plain `http://` the screens work but those three do not.
`npx expo start` (Expo Go) still works for development but is not needed to use the app.

### 11.6 Refresh the SFDA data

```bash
uv run pharmavique sfda-update --run-id <new run id>     # drug registry, incremental
bash scripts/recollect_safety_lists.sh                    # the six safety lists, end to end
```

**Weekly refresh.** GitHub Actions runs `scripts/weekly_refresh.sh` every Friday and writes a log and a
summary per step under `data/refresh/<date>/` (git-ignored): drugs and prices (`sfda-update`, load, search
reindex, look-alike names), the fast lists (shortages, safety notices, approvals, circulars) and the alerts.
It is polite, safe to repeat, resumes a crawl the site interrupted, and a failing step does not stop the next
one. Details: [SCRAPING_ON_GITHUB.md](docs/SCRAPING_ON_GITHUB.md). The snapshots live in the database; only
the baselines `full-20261116` and `lists-1` are committed.

## 12. Configuration reference

All settings are environment variables with the `PHARMAVIQUE_` prefix, read from `.env`. Secrets are never
committed; [`.env.example`](.env.example) lists every variable with placeholders.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | none | PostgreSQL connection (async driver) |
| `SHELF_SCAN_ENABLED` | `true` | The pharmacist's shelf scan (many boxes in one photo); every box is still confirmed by the pharmacist. Set `false` to switch it off |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | none | Cloudflare Workers AI (free 10,000 Neurons a day, shared by all models). With both set, the assistant's model falls back to `@cf/google/gemma-4-26b-a4b-it` there when Groq is rate limited, slow or unreachable; Cloudflare also serves bge-m3 embeddings (identical vectors) and the first vision reader (Llama 4 Scout) (`CLOUDFLARE_LLM_MODEL` changes it) |
| `TAVILY_API_KEY` | none | Web search for the assistant (ADR-017): used only for a medicine the registry does not know, with the product's name alone; results are shown as unverified. Free plan 1,000 searches a month. Without it the tool is off |
| `EMAIL_BACKEND` | `console` | `console` prints emails in the API output (development only, refused in prod); `smtp` sends through any provider |
| `EMAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS` | sender, none, `587`, none, none, `true` | The SMTP provider (the password only from the environment) |
| `PUBLIC_URL` | empty | The https address of the API, for the unsubscribe link in emails |
| `REDIS_URL` | none | Redis connection: shared rate limit, read cache, audio links (use `127.0.0.1`, not `localhost`, on Windows) |
| `CACHE_TTL_SECONDS` | `600` | How long a cached search or drug-page answer lives at most |
| `TRUSTED_PROXY_HOPS` | `0` | Reverse proxies of ours in front of the API (1 behind one load balancer) |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `10`, `20` | Database connections per API process |
| `LOG_LEVEL` | `INFO` | What the API and the crawl commands write to their logs |
| `ANSWER_TIMEOUT_SECONDS` | `80` | Time the assistant has for one answer |
| `JWT_SECRET` | none | Signs access tokens, at least 32 random characters; production refuses to start without it (or with a shorter one); elsewhere the account endpoints answer 503 |
| `CORS_ORIGINS` | local app origins | Browser origins allowed to call the API |
| `RATE_LIMIT_PER_MINUTE` | `300` | Requests per minute per client address; `0` turns it off |
| `HEAVY_RATE_LIMIT_PER_MINUTE` | `30` | The same for the assistant, voice and scan endpoints |
| `MEDIA_DIR` | `data/media` | Folder with the product picture files the API serves |
| `GROQ_API_KEY` | none | Assistant model, prompt guard, speech to text, optional voice |
| `OPENROUTER_API_KEY` | none | Embeddings and vision models |
| `ELEVENLABS_API_KEY` | none | Saudi Arabic voice |
| `LLM_PROVIDER` | `groq` | `groq` or `openrouter` |
| `LLM_MODEL` | `openai/gpt-oss-120b` | Language model with tool calling |
| `PROMPT_GUARD_MODEL` | `meta-llama/llama-prompt-guard-2-86m` | Injection classifier; empty disables it |
| `EMBEDDING_MODEL` | `baai/bge-m3` | Embedding model |
| `EMBEDDING_DIMENSIONS` | `1024` | Vector size stored in pgvector |
| `VISION_MODELS` | two free vision models | Tried in order after Cloudflare to read the text of a scan |
| `CLOUDFLARE_VISION_BACKUP_MODEL` | Mistral Small 3.1 | The second reader of prescriptions and shelves, and the first backup for boxes; empty goes back to one reader |
| `VISION_PAIR_TIMEOUT_SECONDS` | `30` | Time each of the two readers has |
| `SCAN_IDENTIFY_TIMEOUT_SECONDS` | `35` | Time the language model has to find the medicines in a scan's text |
| `OCR_MODELS` | Llama 4 Scout, Mistral Small 3.1 | Cloudflare vision models for the OCR of scanned documents, tried in order |
| `STT_MODEL` | `whisper-large-v3-turbo` | Speech to text |
| `ELEVENLABS_MODEL` | `eleven_v3` | ElevenLabs model |
| `ELEVENLABS_VOICE_ID` | a default voice | Set to a Saudi Arabic voice from the ElevenLabs voice library |

## 13. Command line reference

| Command | Purpose |
|---|---|
| `pharmavique sfda-scrape --run-id ID` | Full crawl of the registered drugs list (resumable) |
| `pharmavique sfda-update --run-id ID` | Incremental refresh against the latest run |
| `pharmavique outbox-relay [--once]` | Deliver the catalog's events to subscribers (the watchlist makes alerts); the weekly refresh runs it with `--once` |
| `pharmavique cache-invalidate` | Make cached search and drug-page answers stale (the weekly refresh and the relay do it) |
| `pharmavique ai-check` | Call every configured AI model once (chat, embeddings, text readers, voice) and report which answer; exit 6 when some fail, 7 when a whole kind is down |
| `uv run python scripts/scan_eval.py --kind shelf --synthetic 4` | Measure the box, prescription or shelf scan on drawn pictures, or on labelled photos (`--labels`) |
| `uv run python scripts/loadtest.py --scenario mixed --concurrency 50` | Measure the read API under load (no targets are assumed) |
| `pharmavique reminders` | Make the alerts for expiry and buy-again dates that are near; the weekly refresh runs it before the emails |
| `pharmavique notify-emails` | Email each person one digest of their new alerts (confirmed addresses that allow it); the weekly refresh runs it |
| `pharmavique analytics-rebuild` | Rebuild the company views' read model from the catalog (the weekly refresh runs it) |
| `pharmavique create-operator --email E` | Create an operator account (password from a prompt or `PHARMAVIQUE_OPERATOR_PASSWORD`) |
| `pharmavique sfda-diff --old A --new B` | Changes between two runs |
| `pharmavique sfda-load --run-id ID [--from-records]` | Load a run into the catalog |
| `pharmavique sfda-lists [--lists a,b]` | Crawl the other SFDA lists |
| `pharmavique sfda-list-details`, `sfda-list-files`, `sfda-list-texts`, `sfda-list-ocr` | Detail pages, documents, PDF text, OCR |
| `pharmavique sfda-lists-load --run-id ID` | Load the lists and link rows to products |
| `pharmavique knowledge-build --run-id ID` | Cut official documents into cited chunks |
| `pharmavique search-reindex` | Rebuild the search index |
| `pharmavique similar-names-rebuild` | Compute and store every product's look-alike names (about two minutes; the weekly refresh runs it after the reindex; `STEPS=names` runs it alone) |
| `pharmavique search "query"` | Try the search from the terminal |
| `pharmavique sfda-images-export`, `-map`, `-report` | Map the stored pictures to the drugs and report the coverage |
| `pharmavique sfda-pictures-load` | Load the drug-to-picture mapping into the catalog |
| `pharmavique interactions-load` | Load DDInter's interaction pairs |
| `pharmavique interactions-load-medic` | Load MeDIC's drug-disease contraindications |
| `pharmavique knowledge-labels` | Fetch US label sections per ingredient (openFDA) and chunk them |
| `pharmavique knowledge-embed` | Give every knowledge chunk a vector |

## 14. API reference

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/auth/register` | Create an account (role patient, pharmacist or company); returns a session |
| POST | `/v1/auth/login` | Sign in; returns a session (access token valid 15 minutes, refresh token 30 days, used once) |
| POST | `/v1/auth/refresh` | Swap a refresh token for a new session |
| POST | `/v1/auth/logout` | End the session of a refresh token |
| GET | `/v1/auth/me` | The signed-in account (Bearer token) |
| DELETE | `/v1/auth/me` | Delete the account and its sessions |
| GET | `/v1/ingredients?q=` | Active ingredient names that start with the text (for the allergy picker) |
| GET, PUT, DELETE | `/v1/me/medicines[/{register_number}]` | My saved medicines, each with its allergy matches (Bearer token) |
| GET, PUT, DELETE | `/v1/me/allergies` | My recorded allergies, by active ingredient name |
| GET | `/v1/me/allergy-check/{register_number}` | Does this medicine contain an ingredient I recorded an allergy to (by name; never a clearance) |
| GET | `/v1/me/alerts` | Alerts about my saved medicines, with the unread count |
| POST | `/v1/me/alerts/read` | Mark one alert, or all of them, as read |
| GET | `/v1/me/digest?days=7` | What changed for my saved medicines, with a template summary |
| GET | `/v1/company/market?ingredient=` | Market map: products, makers, forms, strengths and price ranges per ingredient set (company or operator role) |
| GET | `/v1/company/gaps?ingredient=&thin_at=` | Strengths and forms with few registered makers, and strength and form pairs that never meet |
| GET | `/v1/company/radar?ingredient=&company=&days=` | New, withdrawn, relisted and repriced products lately |
| GET | `/v1/company/companies?q=` | Registered marketing companies, spellings of one name merged, most products first |
| GET | `/v1/company/overview?company=&q=` | One company's products: counts, price range, listing status |
| GET | `/v1/company/rivals?company=` | Per product: the other companies that register the same ingredients, strength and form, with their prices (registry rows, not a statement of equivalence) |
| PUT | `/v1/me/medicines/{n}/status` | Mark a saved medicine as one I take now (`current`) or took before (`past`) |
| PATCH | `/v1/me/medicines/{n}/dates` | When my box expires and when I want to buy it again (`expires_on`, `buy_again_on`; null clears one) |
| GET, POST | `/v1/me/people` | The family members I keep medicines for; add one (signed in) |
| PATCH, DELETE | `/v1/me/people/{id}` | Rename a member, or delete them with their medicines, allergies and alerts (signed in) |
| | `?person={id}` | On `/v1/me/medicines`, `/allergies`, `/allergy-check` and `/history`: whose; left out, mine |
| GET | `/v1/me/history/check/{n}` | A drug against the medicines I take now: recorded interactions, duplicate ingredients, my allergies (never advice) |
| GET | `/v1/me/history/interactions` | Recorded interactions among the medicines I take now |
| POST | `/v1/auth/verify-email`, `/v1/auth/resend-code` | Confirm the email with the emailed code (this opens the first session); ask for a new code (always the same answer) |
| POST | `/v1/auth/forgot-password`, `/v1/auth/reset-password` | Email a code to choose a new password (always the same answer); the code and the new password end every old session and sign in (ADR-023) |
| PUT | `/v1/auth/me/notifications` | Switch notification emails on or off |
| GET, POST | `/v1/auth/unsubscribe?token=` | The link in a notification email: asks first, then switches email notifications off |
| GET | `/v1/features` | Which optional features this server has switched on |
| GET, POST | `/v1/me/shelf`, DELETE `/v1/me/shelf/{n}` | A pharmacist's shelf list: the medicines they confirmed after a shelf scan (pharmacists only) |
| GET | `/v1/me/shelf/alerts?days=90` | The shelf medicines with a shortage, an SFDA notice, a withdrawal or a price change (pharmacists only) |
| GET | `/v1/operator/quality` | Data-quality counts, official-list linking, refresh status (operator role) |
| GET | `/health` | Liveness |
| GET | `/ready` | Readiness: database and shared store reachable (200 or 503) |
| GET | `/metrics` | Prometheus metrics |
| GET | `/v1/search?q=&limit=&include_withdrawn=` | Find drugs by name, ingredient or register number |
| GET | `/v1/search/smart?q=&limit=` | Signed in: the name search, and when it finds nothing good, a model reads health sites for the active ingredients of a need or a foreign brand and searches the registry by them, with sources (ADR-026) |
| GET | `/v1/products/{register_number}` | Product card |
| GET | `/v1/products/{register_number}/details` | Drug page: every field with provenance |
| GET | `/v1/products/{register_number}/same-ingredient` | Same ingredient set, cheapest first, with verdict |
| GET | `/v1/products/{register_number}/picture` | The drug's real picture (404 when it has none) |
| GET | `/v1/products/{register_number}/shortage` | Whether SFDA lists the drug as short (with how sure the link is) and the same-ingredient products, each with its computed verdict |
| GET | `/v1/products/{register_number}/similar-names` | Drugs whose names are spelled or sound alike (informational, not reviewed by a pharmacist yet) |
| GET | `/v1/similar-names?register_numbers=` | The same for up to 30 search results at once: only the strong matches with a different ingredient |
| GET | `/v1/compare?a=&b=` | Two drugs side by side: facts, the fields that differ, and the computed equivalence verdict |
| POST | `/v1/interactions/check` | Recorded interactions and duplicated ingredients among 2 to 20 products |
| GET | `/v1/interactions/contraindications/{register_number}` | Conditions the product's ingredients are contraindicated with, with label text and source |
| POST | `/v1/assistant/ask` | Cited answer to a question; signed in, it is saved in a conversation (`conversation_id`) |
| GET | `/v1/assistant/conversations` | My saved conversations, pinned first; `q` searches (ADR-022) |
| GET, PATCH, DELETE | `/v1/assistant/conversations/{id}` | Read one, rename or pin it, delete it |
| DELETE | `/v1/assistant/conversations` | Delete every conversation in my list |
| POST | `/v1/assistant/conversations/{id}/title` | Let the model name it after the first answer |
| POST, DELETE | `/v1/assistant/conversations/{id}/share` | Share by link, or stop sharing |
| GET | `/v1/shared/{token}` | A shared conversation (public, not indexed) |
| POST | `/v1/voice/transcribe` | Audio upload to text |
| POST | `/v1/voice/drug-name` | The drug name inside a spoken request, to search for |
| POST | `/v1/voice/speak` | Text to audio in the Saudi Arabic voice; with `as_link` a one-time link for the app's player |
| GET | `/v1/voice/audio/{key}` | Fetch a spoken answer once (expires after 10 minutes) |
| POST | `/v1/recognition/scan?kind=box` or `kind=prescription` | Photo to medicine lines with registry candidates |
| GET | `/v1/recognition/barcodes/{gtin}` | Which product a box's barcode is, as far as people confirmed (signed in) |
| POST | `/v1/recognition/barcodes` | Say which product a barcode is (signed in) |
| GET, PUT | `/v1/recognition/corrections/consent` | May my corrections be kept; a no deletes them (signed in) |
| POST | `/v1/recognition/corrections` | Say which product a misread name was (signed in, kept only with consent) |

Example: ask the assistant.

```http
POST /v1/assistant/ask
Content-Type: application/json

{"question": "What is the active ingredient of Panadol Extra?", "level": "pharmacist", "spoken": false}
```

```json
{
  "answer": "Panadol Extra contains paracetamol 500 mg and caffeine citrate 65 mg per tablet [1].",
  "citations": [
    {"number": 1, "source_id": "catalog:0206257530", "kind": "catalog",
     "url": "https://www.sfda.gov.sa/en/drugs-list", "published": null, "title": "PANADOL EXTRA TAB"}
  ],
  "grounded": true, "general": false, "urgent": false, "refused": false,
  "level": "pharmacist", "tools_used": ["search_drugs", "drug_details"],
  "disclaimer": "Informational only, not medical advice. ..."
}
```

Example: scan a box.

```json
{
  "kind": "box",
  "status": "needs_review",
  "lines": [{
    "raw_text": "Panadol Extra", "name": "Panadol Extra", "strength": null, "form": "tablet",
    "dose": null, "needs_review": true, "confidence": "confident", "one_match": true,
    "candidates": [
      {"register_number": "0206257530", "trade_name_en": "PANADOL EXTRA TAB", "score": 1.0,
       "ingredients": [{"name": "PARACETAMOL", "strength": "500", "unit": "mg"},
                       {"name": "CAFFEINE CITRATE", "strength": "65", "unit": "mg"}],
       "dosage_form_en": "Tablet"},
      {"register_number": "2207257788", "trade_name_en": "PANADOL EXTEND 665MG F.C. TABLETS", "score": 0.611,
       "ingredients": [{"name": "PARACETAMOL", "strength": "665", "unit": "mg"}],
       "dosage_form_en": "Film-coated tablet"}
    ]
  }]
}
```

## 15. Testing and quality gates

Run before every commit and in CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy src tests            # strict typing
uv run lint-imports              # the eight architecture contracts
uv run pytest                    # unit, architecture and integration tests
cd mobile && npx tsc --noEmit    # the app's types
```

- About 1,340 automated tests (83% line coverage on the unit tests): unit tests per layer, architecture
  tests, and about 70 integration tests against a real PostgreSQL and Redis. CI runs the tests that need
  no database (`-m "not integration"`); the integration tests are run on a developer machine with
  `docker compose up -d db redis` and are part of "done".
- CI also runs `ruff check .` over the whole repository (scripts included), not only `src` and `tests`.
- Tests come before adapters, and every bug fix starts with a failing test.
- Phone-size browser tests of the website ([`tests/e2e/web`](tests/e2e/web)): every test runs on WebKit
  at an iPhone size and on Chromium at an Android size. They check that the screens are laid out from
  the right, nothing is wider than the screen, search opens a drug page with its disclaimer and trust
  grade, guests are asked to sign in for the assistant, scan and voice, the tabs and buttons are
  announced to screen readers, and the search box does not zoom the iPhone. They only read, so they may
  point at the live site. Skipped unless an address is given:

  ```bash
  uv run --extra scraper playwright install webkit chromium        # once
  PHARMAVIQUE_E2E_URL=http://127.0.0.1:8000 uv run --extra scraper pytest tests/e2e/web
  ```
- Every port has a fake adapter, so AI behaviour (tool calls, citations, guardrails, fallbacks) is tested
  with scripted models and mock HTTP transports, without network access or keys.

## 16. Security and privacy

- No secrets in the repository: keys live only in `.env` and the environment.
- Health data is minimised: photos and audio are processed in memory and dropped with the request;
  questions, answers, images and audio are never logged.
- Provider keys are sent only in the Authorization header of their own provider and never appear in errors.
- Text from official documents is treated as data and never as instructions to the model.
- Crawling is polite: robots.txt, throttling, a clear user agent, stop on blocks, no CAPTCHA bypass.
- The API limits requests per client (lower for the assistant, voice and scan), caps upload sizes and
  restricts browser origins. It has **no sign-in yet**: do not expose it to the internet without a gateway
  that authenticates callers.
- The repository is public and protected: secret scanning with push protection, Dependabot alerts and
  updates, a protected `main` (no force push or deletion), CI with a read-only token and actions pinned to a
  commit. Reporting a vulnerability and the full policy: [SECURITY.md](SECURITY.md).

## 17. Repository layout

```
src/pharmavique/
  <context>/
    contracts/        published language of the context
    domain/           entities, value objects, rules, events
    application/      use cases and ports
    infrastructure/   adapters: Postgres, HTTP providers, LangGraph, crawlers
    presentation/     HTTP and CLI adapters
  shared_kernel/      market, currency, money, provenance, text normalization
  foundation/         database engine, throttling, robots rules, concurrency
  bootstrap/          composition root: settings, API, CLI, observability
tests/
  unit/ · architecture/ · integration/
mobile/               Expo app (Expo Router), right-to-left, light and dark
pharmavique-wireframes/  wireframe canvas and brand assets
data/                 the dataset and the database snapshot (see data/README.md)
docs/                 architecture, ADRs, plans, data sources, media
scripts/              crawl, OCR, daily refresh, database snapshot and restore
migrations/           Alembic environment
```

## 18. Documentation index

| Document | Content |
|---|---|
| [Project brief](docs/PROJECT_BRIEF.md) | Goals, audiences, scope |
| [Architecture](docs/ARCHITECTURE.md) | Contexts, layers, data ownership |
| [AI architecture](docs/AI_ARCHITECTURE.md) | Search, OCR, assistant, retrieval design |
| [Domain model](docs/DOMAIN_MODEL.md) | Aggregates, value objects, invariants |
| [Features](docs/FEATURES.md) | Product decisions |
| [Phase 2 plan](docs/PHASE_2_PLAN.md) | Application and AI plan with the owner's decisions |
| [Phase 3 plan](docs/PHASE_3_PLAN.md) | Accounts, alerts, company views, scale, shortages, compare, LASA |
| [ADR-009](docs/adr/ADR-009-identity-and-sessions.md) | Accounts, roles and sessions |
| [ADR-010](docs/adr/ADR-010-outbox-relay-and-alerts.md) | Outbox relay, watchlist, allergies and alerts |
| [ADR-011](docs/adr/ADR-011-company-views-and-quality-board.md) | Company views and the operator's quality board |
| [ADR-012](docs/adr/ADR-012-shared-state-read-cache-and-jobs.md) | Shared state and the read cache |
| [ADR-016](docs/adr/ADR-016-email-confirmation-and-notifications.md) | Email confirmation with a one-time code, and email notifications |
| [ADR-015](docs/adr/ADR-015-shelf-scan.md) | The pharmacist's shelf scan, behind a flag |
| [ADR-014](docs/adr/ADR-014-medicine-history-as-memory.md) | The patient's medicine history checked against a new drug |
| [Performance](docs/PERFORMANCE.md) | Measured baselines and what a large deployment needs |
| [Scan evaluation](docs/SCAN_EVALUATION.md) | How the box, prescription and shelf scans were measured, and how to measure real photos |
| [Phase 0 report](docs/PHASE_0_REPORT.md) | The nine trust-foundation items: what was done, what the tests found, what is left |
| [ADR-022](docs/adr/ADR-022-saved-assistant-conversations.md) | Saved assistant conversations, share links, and the encryption decision |
| [ADR-023](docs/adr/ADR-023-password-reset-with-an-emailed-code.md) | Choosing a new password with an emailed code |
| [ADR-025](docs/adr/ADR-025-ai-audit-2026-12.md) | The AI audit of 2026-12: two-stage scan, claim check, Cloudflare OCR, `ai-check` |
| [ADR-029](docs/adr/ADR-029-weekly-refresh-and-removals.md) | The weekly refresh, notice alerts, and why pharmacies and jobs were removed |
| [ADR-030](docs/adr/ADR-030-every-stored-picture.md) | Every usable stored picture is shown; another strength is labelled approximate |
| [ADR-031](docs/adr/ADR-031-barcodes-confirmed-by-people.md) | A barcode names a product once people confirm it |
| [ADR-032](docs/adr/ADR-032-learning-from-corrections.md) | A misread name offers what people picked for it before |
| [ADR-033](docs/adr/ADR-033-family-members.md) | Family members inside one account |
| [ADR-034](docs/adr/ADR-034-page-for-the-doctor.md) | A page to print for the doctor |
| [Runbook](docs/RUNBOOK.md) | Outages, health checks, Vercel rollback, Neon restore and its drill, moving to Docker |
| [Hand-off](docs/HANDOFF.md) | Where the project stands, how to run it, what is done and what is next: start here when taking over |
| [Data sources](docs/DATA_SOURCES.md) | Every source and its probe results |
| [SFDA scraper](docs/SFDA_SCRAPER.md) | Crawler behaviour and site quirks |
| [Media pipeline](docs/MEDIA_PIPELINE.md) | Product pictures |
| [UI design and wireframes](pharmavique-wireframes/README.md) | Wireframes, app screens, design system |
| [Data layout](data/README.md) | Every data folder: source, size, rebuild command |
| [Security policy](SECURITY.md) | Reporting, protections, known limits |
| [Open questions](docs/OPEN_QUESTIONS.md) | Unknowns waiting for decisions |
| [ADR-001](docs/adr/ADR-001-modular-monolith-vs-microservices.md) · [002](docs/adr/ADR-002-job-queue.md) · [003](docs/adr/ADR-003-search-strategy.md) · [004](docs/adr/ADR-004-scalability.md) · [005](docs/adr/ADR-005-ai-providers-behind-ports.md) · [006](docs/adr/ADR-006-pgvector-and-document-chunks.md) · [007](docs/adr/ADR-007-langgraph-in-infrastructure.md) · [008](docs/adr/ADR-008-interactions-context.md) | Architecture decision records |

## 19. Roadmap

Built so far: the registry, search, drug pages, equivalence, the assistant and voice, the scans (box,
prescription, shelf), interactions, accounts with email confirmation, saved medicines and alerts (in the
app and by email), the patient's medicine history, company and operator views,
the shared cache and the load test. What is next, in the order that matters:

1. **Run the app on a real phone** and fix what shows. The app has only been type-checked.
2. **Owner decisions and set-up:** the sending address and SMTP provider (Q-38), `PHARMAVIQUE_JWT_SECRET`,
   and the accounts listed in [HANDOFF.md](docs/HANDOFF.md) section 6.
3. **Real photos** (Q-32): photos taken in a Saudi pharmacy and prescriptions written in Saudi Arabia, their
   labels checked by a pharmacist; have a pharmacist review a sample of the similar-name warnings (Q-26).
4. **Class allergies**, and changing the email address.
5. **A company account tied to its registered name.**
6. **Deployment for many users:** load balancer, PgBouncer, a read replica, managed Redis with failover, a
   CDN, shared storage for pictures, and a load test from separate machines.
8. **Egypt** as a CSV-import adapter marked unverified (no scraping), and the legal review once the
   project is meant for real users.

## 20. Disclaimer

Pharmavique provides information from official registry data and public SFDA publications. It is not
medical advice and does not replace a doctor or a pharmacist. It never gives a personal dose and never
tells anyone to stop or switch a prescribed medicine.
