# ADR-025: the AI audit of 2026-12: a two-stage scan, a claim check, Cloudflare OCR, ai-check

Status: accepted, 2026-12-02. Builds on ADR-005 (providers behind ports), ADR-007 (LangGraph in
infrastructure) and ADR-017 (web search).

## Context

Every AI feature was run live against the local database and the real providers. Each one worked at
its core, but the audit measured these faults:

1. A name typed with a joined Arabic article ("للبروفين", "بالبنادول") was not matched to its
   product.
2. Answers built from web pages or documents could add sentences the sources do not support, and
   the web search returned clinic adverts beside official pages.
3. Only five label sections were stored (interactions, patient information, pregnancy,
   contraindications, nursing), so "what are its side effects?" had no source.
4. Groq answered HTTP 429 under load and the chain moved on at once, even when the limit cleared
   in two seconds; a model the provider had removed (404, terms not accepted) was tried on every
   question.
5. The Cloudflare backup (Gemma) wrote about "your previous question" in a new conversation.
6. The scan asked one vision model to read the picture, decide what is a medicine, and correct
   misspellings, all at once. Vision models read well but reason and search badly, so a misread
   name became a confident wrong product or nothing.
7. Scanned SFDA PDFs were read by the OCR built into Windows, which reversed Arabic word order,
   read Arabic letters as noise, and only ran on a Windows PC.

The owner's rule for every fix: generic, never tuned to the drug or the case that exposed it.

## Decision

- **Scan in two stages** (`recognition`):
  - A `TextReader` port only transcribes every line it sees (`TRANSCRIBE` prompt). It does not
    decide, correct or search. `FallbackTextReader` tries Cloudflare Llama 4 Scout and then the
    free OpenRouter models.
  - A `MedicineIdentifier` port, an LLM with a `search_registry` tool
    (`LlmMedicineIdentifier`), reads that text, searches the registry as often as it needs, and
    names the medicines. (Since 2026-12-24 it is asked once and has no tool, see the amendment at
    the end.)
  - Our code (`ExtractThenIdentify`) checks every answer:
    - the source line must appear in the transcription;
    - a name that differs from the text must be one the search returned (replaced on 2026-12-24: a
      name keeps every letter that is written, see the amendment at the end);
    - a strength must appear in the text;
    - a prescription never shows the written line, which can carry a dose.
  - When the identifier fails or is not configured, each line is searched directly, and only lines
    whose best match reaches `PHARMAVIQUE_SCAN_MIN_SCORE` are kept.
- **Claim check.** An answer that cites a web page or a document goes through a second model call
  (`ClaimChecker`), which lists the sentences its sources do not support. Those sentences are
  removed; an answer left with nothing says so. A failed check keeps the answer. Each source gets
  a fair share of the check's space (a long product list once hid the label text). The web search
  is limited to official and reference health sites (`PHARMAVIQUE_WEB_SEARCH_DOMAINS`).
- **Arabic articles.** `arabic_word_forms` cuts joined articles (ال، بال، كال، لل, with و or ف
  before them) from words of more than three letters. Both the name match and the search use it.
- **Labels.** Every safety section of an openFDA label is stored (indications, boxed warning,
  warnings, precautions, adverse reactions, contraindications, the OTC "do not use / ask a doctor
  / stop use" sections, pregnancy, lactation, patient information). Dosing and overdose sections
  are never stored. A cached label records its format, so an older file is fetched again.
- **Which label stands for an ingredient** (2026-12-02). The label's whole generic name, with its
  salt, form and strength words set aside, must be the ingredient (`is_label_of`); any other word
  is another ingredient. Comparing only the first word had given "olmesartan" the label of an
  olmesartan and hydrochlorothiazide product (97 products), "zinc" that of zinc oxide and
  "calcium" that of calcium acetate. A metal named alone takes only a label of that same name, a
  homeopathic label is never taken, the US biologic suffix ("-vfrm") and an "L-" prefix are the
  same ingredient, up to four pages of results are read when combinations fill the first, and a
  one-word French "-ine" spelling is tried without its "e". A label of before that the rule still
  accepts is kept unchanged (its chunks and their vectors stay); any other is fetched again.
- **A label for each use** (2026-12-02, the owner's request). One label per ingredient let the
  label of one use speak for another: a cosmetic serum's label for hyaluronic acid eye drops, an
  eye procedure's label for riboflavin vitamins. Products are now grouped by the use their
  registered dosage form names (`knowledge/domain/label_routes.py`: oral, eye, ear, nose,
  inhalation, injection, skin, rectal, vaginal, mouth, dialysis, irrigation, bladder; "Eye
  ointment" is an eye product, "Gel for injection" an injection). Each group gets a label whose
  openFDA routes are that group's (`OPENFDA_ROUTES`), cached as `<key>@<group>.json`. A group with
  no such label gets none rather than another use's. A form that does not say its use
  ("Solution", "Drops", 294 of 9,265 products) keeps the label of any use. Two groups with the
  same label share its chunks; the label of before keeps its row key, so its chunks and vectors
  stay. A chunk title names the label's routes ("US label for ophthalmic use"), so a search
  without a product still tells the uses apart.
- **Rate limits.**
  - The model chain honours `retry-after`: when every model is busy and one is free within 10 s,
    it waits once.
  - A model that answers 404, `model_terms_required` or `model_decommissioned` is set aside for an
    hour.
  - Cloudflare's Gemma moves to last, after the free OpenRouter models.
- **No invented history.** With no earlier turn, the prompt says this is a new conversation. A
  sentence that still refers to an earlier question is removed in code.
- **Cloudflare OCR.** `foundation/ocr.py` (`VisionOcr`) sends each picture, or each PDF page drawn
  by PDFium (`pypdfium2`), to Cloudflare vision models with the same transcribe-only prompt. The
  Windows OCR and its PowerShell scripts are deleted, and the text stays marked `ocr: true`.
- **Answer length.** Both image readers send `max_tokens`: Cloudflare's own default cut a full
  page off mid-text.
- **`pharmavique ai-check`** calls every configured chat model, embedder, text reader and voice
  model once, and reports each as ok or failed with the reason. Exit codes: 0 when every model
  answers, 6 when some fail, 7 when a whole kind is down.

## Consequences

- A scan costs two model calls or more instead of one, and the identifier's time limit
  (`PHARMAVIQUE_SCAN_IDENTIFY_TIMEOUT_SECONDS`, 35 s) comes out of the job's time.
- In return, a misread or misspelt name can still be found, and the identifier cannot name a
  product the registry search did not return. (Since 2026-12-24 it changes no name at all: a person
  finds a misread name among the closest registered ones.)
- An answer that cites the web or a document costs one more model call.
- OCR now needs a Cloudflare account and token, and runs on any machine.
- Arabic letters and word order are read correctly. Arabic-Indic digits are still sometimes
  misread (measured on a scanned SFDA letter); that is why the text stays marked as OCR.
- The production database needs the label refresh (`knowledge-labels`, then `knowledge-embed`)
  before the new sections can be retrieved there.

## Checked again in the full QA run (2026-12-02)

- **The scan's plain search reads the name part of a line.** With the identifier busy, a clean
  printed prescription came back "nothing read": each whole line ("1. Augmentin 1 g tab 1 x 2 for 7
  days") matched its product at 0.55 to 0.75, under the 0.9 bar. The plain search now drops the
  list number and everything after the first strength (`name_part`), which matches at 0.95; a line
  with no strength is searched whole, so nothing weak is let through.
- **The identifier's last answer is asked with no tools bound**, as the smart search's is (ADR-026):
  a model still searching could call one more tool instead of answering, and the scan then fell
  back to the plain search.
- **The claim check also runs on safety and interaction answers**, not only on information answers
  and answers with free text: "can I take Augmentin?" was answered from registry rows alone with an
  interaction "not recorded" that was never looked up, and with other antibiotic families to take.
- **A source the turn never consulted is not reported.** A sentence that names DDInter (or "the
  interactions source") without `check_interactions`, or a US label, DailyMed or MeDIC without
  `search_documents` or `contraindications`, is removed in code before the claim check, so it goes
  even when the claim check cannot run (free plans busy).
- **No alternative to a medicine that does not suit.** The prompt now says to report what the
  sources record about an allergy, condition or interaction and never to name another medicine,
  ingredient or class to use instead: the doctor or pharmacist chooses.
- **No pharmacy stock claim.** A sentence saying a product is available, sold or in stock at
  pharmacies is removed in code: the registry's "marketed" status came out as "متاح في الصيدليات",
  and no source records stock (prompt rule 8).
- **A line that names only an active ingredient is never confident.** A box showing "Dinoprostone"
  was matched to PROPESS (another dinoprostone product) as confident: an exact ingredient scores
  0.9, the confidence bar. The candidate finder now marks a product found through an ingredient the
  line names (and none of its brand words), and such a candidate never makes a line confident.
- **A phone number no tool returned is removed.** Only 997 (ambulance), 911 (unified emergency
  number) and 937 (Ministry of Health, checked on moh.gov.sa) may be given without a tool. Any other
  number in a sentence about calling was written from memory, so the sentence goes.
- **The dose, stop and switch checks know the feminine and plural forms.** An answer about Tobrex
  addressed a woman ("أوقفي القطرة وراجعي الصيدلي"): the stop rule knew only "أوقف", and the
  consult rule only "راجع". Both, and the dose and "you can take" rules, now take the endings ي،
  ين، وا. The sentence above stays allowed because it sends the person to the pharmacist.
- **The prompt names the only phone lines and keeps the tools to itself.** Asked for the poison
  center, the model said the person had written 997, called it the unified emergency number and
  said which tools it had not called. Rule 13 lists 997 (ambulance), 911 (unified emergency number)
  and 937 (Ministry of Health), forbids describing the tools, and forbids saying the person wrote
  something they did not. The rules are numbered in order again (the web and site rules repeated
  9 and 10).
- **A scan never names a product of another strength than the one written.** A prescription line
  "Amoxil 250mg/5ml" came back as the 125 mg/5 ml suspension, marked confident: the identifier
  picked that registry name, and the candidate finder counted the shared "5 ml" as a matching
  strength. A volume is no longer a strength, another strength weighs more than a plainer name, a
  candidate whose name carries another strength never makes a line confident, and a registry name
  of another strength is replaced by the written name up to its strength (never the dose after
  it). Arabic grams ("١ غم", "غرام") are read as strengths too.
- **An identifier answer with nothing usable falls back to the plain search.** A photographed
  prescription came back "nothing read" on the live site while the free models were busy, though
  the same photo was read and identified locally. When the identifier names no medicine, or none
  that is on the image, the plain search over the name part of each line still looks.

## Amendment, 2026-12-24: what handwriting and real shelves changed

The scan was run for the first time on real pictures: 36 prescriptions (33 of them handwritten) and 21
photos of one shelf from close. The numbers are in [SCAN_EVALUATION.md](../SCAN_EVALUATION.md); the shelf's
own changes are in [ADR-015](ADR-015-shelf-scan.md).

- **The identifier may not change a name.** It was allowed any name its registry search had returned, to
  correct a misread letter. The search always returns the closest names, however far, so the model
  renamed what it did not know to another real medicine: Musidin became Fucidin, Lanzit became Lanoxin,
  Mirabet became Betmiga, Livliv became Livial. It corrected no misread name on seven shelves. Now only
  spaces, marks and case may differ from the written line. A misread name stays as read and
  `uncertain`, with the closest registered names under it for a person to choose from.
- **So the identifier no longer searches.** The search was its tool for correcting names. Since it may not
  change one, it searched the names it had read only to answer them as read. Without the tool the same
  texts gave the same results: 12 of 23 names on 8 prescriptions (11 with it), 7 of 9 on 9 boxes (7), and
  5 extra lines on those boxes instead of 9. A scan now asks the chat model once instead of twice or more,
  out of 100 free requests a day for each model. With the tool, `gpt-oss-120b` also failed 23 of 31
  requests: it called a tool named "JSON", which does not exist.
- **Two models read a prescription at the same time**: Llama 4 Scout, whose names are taken because it
  reads handwriting better, and Mistral Small 3.1, which only confirms them (or stands in when Scout
  fails). A name that only one of them wrote is never `confident`: alone, Mistral wrote "Motilium" for a
  handwritten "Mobitil", and both are real medicines. Both run on Cloudflare; each has 30 seconds
  (`PHARMAVIQUE_VISION_PAIR_TIMEOUT_SECONDS`), and an empty
  `PHARMAVIQUE_CLOUDFLARE_VISION_BACKUP_MODEL` goes back to one reader. A box is still read by one model;
  Mistral is its first backup.
- **What the second reader costs.** A prescription takes 67 neurons with both (Scout 37, Mistral 30)
  instead of 37, and a shelf 66. Cloudflare gives 10,000 free ones in any 24 hours, not a new share at
  midnight ([SCAN_EVALUATION.md](../SCAN_EVALUATION.md#what-a-scan-costs)): about 150 scans of a
  prescription or a shelf a day, shared with the search vectors. That is worth paying while the app has
  few users, because one reader alone was sure of names nobody had written; more users need the paid plan
  (Q-48).
- **A dose is never shown as a strength or inside a name.** The model returned "Nodosis 1BD" with the
  strength "1BD". An amount by weight ("625 mg", "0.05%") is a strength. A number without a unit, or in
  international units ("Lantus 20 IU" is how insulin is prescribed), is shown only when a registered
  product of that name has that strength; otherwise it is left out of what the person sees.
- **Confirming a line takes a product only when what was read leaves one** (`one_match` in the answer).
  The app used to take the first product of every confident line, so "Augmentin" with no strength became
  the 228 mg suspension. A name without its strength leaves every product that starts with it, and a
  strength without its form leaves the forms (the only registered Lasix of 20 mg is an ampoule). In
  those cases the person picks, and every product of that name is offered, up to ten: 2,392 of the 9,291
  listed products share their brand with three others or more. Each one shows its ingredients, strength and form,
  because 2,600 share their whole name with a product of another strength or form. The ingredient and the
  form printed beside a name are no part of it: "Olfen diclofenac sodium 50 mg" may be a tablet, not only
  the gel, whose registered name is shorter. A name that is only an ingredient leaves every product with
  that ingredient: a box of ACRETIN also prints "Tretinoin", which offered another company's cream alone.
- **Micrograms.** "One-Alpha 0,25 µg" did not match "ONE-ALPHA CAPS 0.25 MICROGM": the registry's
  spelling "microgm" is now a unit, and a number without its unit may be milligrams, micrograms or
  grams ("Euthyrox 50", "Augmentin 1"). The stored search names change with the next refresh.
