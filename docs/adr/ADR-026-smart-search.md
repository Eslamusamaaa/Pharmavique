# ADR-026: smart search: the web names the active ingredients, the registry is searched by them

Status: accepted, 2026-12-02. Builds on ADR-003 (search strategy), ADR-005 (providers behind ports)
and ADR-017 (web search).

## Context

The name search (trigram similarity over trade names and ingredients, ADR-003) scores 98% on typed
and misspelt names. It cannot answer what is not a registry name. Measured live on the local
registry before this change:

- "حبوب ضغط" (blood pressure pills) and "مضاد حيوي للحلق" (an antibiotic for the throat): nothing.
- "دواء الحموضة" (an acidity medicine): acyclovir, because "دواء" looks like the maker "Dawaa".
- "مسكن للصداع" (a headache painkiller): sugammadex.
- "ليبيتور" (Lipitor, not registered in Saudi Arabia): Lipicure, a look-alike name.

The owner asked for an agent that searches the registry, and asked that it learn the active
ingredients from the web, not from the leaflets: the leaflets cover only some of the products.

## Decision

`GET /v1/search/smart` runs the quick name search first. When that finds what was typed (an exact
match, or a best score of 0.8 or more) it answers at once, and no model is called. When it is
weak, a chat model gets three tools:

- `search_names`: the registry name search, with several spellings at once (Arabic and Latin).
- `web_lookup`: Tavily limited to official and reference health sites (`web_search_domains`).
- `products_with_ingredient`: registry products whose ingredient names contain every active word
  of the asked ingredient (salt words ignored, a named metal required), one-ingredient products
  first.

The model is told never to use its memory for what a medicine contains or treats. Our code then
checks its answer (`search/application/smart.py`):

- a "name" product must be one `search_names` returned with a score of 0.8 or more for one of
  the spellings searched: a look-alike name is another medicine;
- a "web" product must be one `products_with_ingredient` returned, its source number must exist,
  and that page's title or snippet must name the product's active ingredient;
- a name is reported as not in the registry only when it was searched and nothing scored 0.8,
  and never when the model says the text is a need rather than a name.

A model that fails or times out (60 seconds) leaves the quick results. Web results carry a Saudi
note that the pharmacist or doctor decides, the sources are listed, and the general disclaimer
stays. The route needs an account (`signed_in_for_ai`), counts as a heavy request for the rate
limit, is kept for an hour in the shared server cache but never in a browser or CDN, and can be
switched off with `PHARMAVIQUE_FEATURE_SMART_SEARCH=false`. The app's search screen calls it only
when its quick results are weak and the person is signed in; a guest sees an invitation to sign
in.

The search context owns the use case, its ports and the model adapter. Bootstrap adapts the catalog
cards (`ProductFactsReader`) and the assistant's Tavily search (`WebLookup`), so no context imports
another.

## Consequences

Measured live after the change (local registry, the configured model chain and Tavily):

| Typed | Found |
| --- | --- |
| حبوب ضغط | amlodipine, lisinopril, enalapril (fda.gov, DailyMed) |
| مضاد حيوي للحلق | benzathine penicillin, azithromycin, cephalexin (drugs.com) |
| دواء الحموضة | Gaviscon, Maalox and other antacids (drugs.com) |
| مسكن للصداع | paracetamol, ibuprofen and aspirin products (DailyMed) |
| ليبيتور | atorvastatin generics; "Lipitor" reported as not in the registry |
| دواء للسكر | metformin, canagliflozin, dapagliflozin (MedlinePlus) |
| بخاخ للربو | budesonide and fluticasone inhalers |
| Nexium, Tylenol | the quick search, no model call |

- The tools take under two seconds; most answers take 5 to 7 seconds. When the first model is busy
  the chain hands over, and an answer took up to 40 seconds.
- Each smart search costs one to three model turns and one or two Tavily credits. The quick-first
  rule, the login, the heavy rate limit and the one-hour cache keep that down.
- The web pages are in English. Ingredient names match the registry's English names; an Arabic-only
  page would name nothing the check can confirm, so its products are dropped rather than guessed.
- The products shown for a need are those whose ingredient a health site names for it, not a
  recommendation. The order is the model's; the pharmacist or doctor decides.

## The same rule in the assistant (2026-12-02)

Asked "انا عايز دواء الحموضة" (I want an acidity medicine), the chatbot named a class of medicines
and what it does from memory and cited only registry rows, which never say what a medicine is for.
Its `web_search` tool was described as only for "a medicine search_drugs did not find".

- `web_search` is now described for a need ("medicines used for heartburn"), a medicine's use or
  how it works, and a medicine the registry lacks; the prompt tells the model to call it first for
  a need and then search the registry by the ingredients it names.
- In code (`AskAssistant`): a question the triage sorts as "what to take for a symptom" must be
  answered with a web page or a leaflet among its sources. Without one the model runs once more
  with that instruction. Still without one (rare: the web search almost always finds a page), the
  model answers from general knowledge, and the answer ends with a note that no source was found
  and that this is general information (`general_knowledge`). This is the owner's decision
  (2026-12-02) and an exception to the rule that the model answers only from what was retrieved.
  The hard limits still apply to it: no dose, no "stop" or "switch", no number no tool returned.
- A question about what a medicine is (`drug_info`) answered from the registry alone now goes
  through the claim check against the registry rows, so a "used for" or "works by" sentence no
  source states is removed whatever its wording (the earlier word list missed "تعمل على تقليل").

Measured live: the acidity, cough and headache questions were answered from a web page or a US
label, cited, with registered products; no retry was needed. An answer takes 35 to 40 seconds (about
six tool calls and the claim check), against 6.5 seconds when it skipped the lookup.

## Checked again in the full run (2026-12-02)

- "Lipitor" gave Lipicure as a "name" product: its name only looks like Lipitor (score 0.31), and
  the model chose it because it remembered the ingredient. A "name" product now needs a score of
  0.8 or more in one of the model's name searches (the same bar as "found what was typed"), and
  the prompt says so. Lipitor now goes through the web: atorvastatin products, cited to DailyMed,
  and "ليبيتور" reported as not in the registry.
- A model still calling tools after the last tool round called one more tool instead of answering,
  and the search fell back to its quick results ("بخاخ للربو" gave nasal sprays). The last question
  is now asked with no tools bound, so the model can only answer.
- Groq's free plan allows 8,000 tokens a minute, and one need search can use more (the history
  is sent again on every turn: about 60,000 characters over six turns for "بخاخ للربو"). Searches
  close together then go to the free backups, which answered 429, 502 or an empty reply. The
  search falls back to its quick results, so nothing breaks, but those searches give name
  matches only until the minute passes. Alone, each search measured answered in 3 to 15 seconds.
- The assistant's rule against telling someone to stop a medicine knew only "stop taking" or
  "stop the medicine". It now also knows the medicine named by its form ("أوقف القطرة", "قف
  الحبوب", "stop the drops") and the short verbs (قف، وقّف). The verb must start its word, so a
  sentence about what a medicine does ("يتوقف الدواء عن العمل بعد فتحه") is no longer taken for
  an instruction. A sentence that also sends the person to the doctor or pharmacist stays allowed,
  as before.
- With the free daily quotas spent, many need searches timed out (30 to 60 seconds) and fell back
  to the quick results. Those are weak look-alikes: "دواء للضغط" gave "Dawaa Health" products
  because the brand is spelled "دواء". That answer was then kept in the shared cache for ten
  minutes, so the same search kept the look-alikes after the models were back. A search whose model
  failed is now served but not kept, and the next request tries the model again.
- The smart search judged the names it searched by the name search's fused rank score (about
  0.016) instead of their similarity, which the API already used. No name ever looked found: a
  model's name picks were all dropped ("nexuim", "panadool" fell back to the quick results after
  40 to 50 seconds) and every name it searched was reported as not in the registry ("بروفن" for
  BRUFEN). It now reads the similarity, as the quick search route does.
- When the model failed, the app showed the quick results (look-alikes such as "Mextine" for
  "مكمل حديد") as if they were the answer. The route now says `busy: true` then, and the app tells
  the person the smart search is busy, that these are only the closest names, and to try again.
