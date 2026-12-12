"""Which stored lists the documents come from, by source (RAG 11)."""

# The official SFDA lists whose documents are cut into chunks (dates, letters, alerts).
SFDA_LISTS = ("dhpc", "safety-alert", "drugs-circulars", "rmm", "safety-labeling")
# The US drug labels (openFDA): `unofficial_unverified`, not an SFDA statement.
US_LABELS = "us-labels"
# What the assistant's document tool may ask for: none is every list.
SOURCES = {"sfda": SFDA_LISTS, "us_labels": (US_LABELS,)}
