"""The way a registered product is used, read from the dosage form the registry writes.

A US label is written for one use: eye drops, an injection, tablets. The same ingredient can be
registered as several of them, and the label of one says the wrong things about another (2026-12:
the eye-drop label of an antibiotic stood for its injection). Products are grouped by use so each
group gets a label for that use. A form that does not say how it is used ("Solution", "Drops") has
no group.

The rules are read in order: the first that matches wins, so "Eye ointment" is an eye product and
"Gel for injection" an injection.
"""

_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("eye", ("eye", "ophthalmic", "intravitreal")),
    ("ear", ("ear",)),
    ("nose", ("nasal", "nose")),
    ("inhalation", ("inhal", "nebuli", "endotracheopulmonary")),
    ("vaginal", ("vaginal", "pessary", "intrauterine")),
    ("rectal", ("rectal", "suppositor", "enema")),
    ("dialysis", ("dialysis", "haemofiltration", "hemodialysis")),
    ("irrigation", ("irrigation",)),
    ("bladder", ("intravesical",)),
    (
        "injection",
        ("inject", "infusion", "parenteral", "implant", "lyophilisate for", "lyophilized"),
    ),
    ("mouth", ("mouthwash", "oromucosal")),
    (
        "oral",
        (
            "oral", "tablet", "capsule", "caplet", "syrup", "lozenge", "granules", "sachet",
            "chewing", "chewable", "effervescent", "sublingual", "orodispersible", "gastroenteral",
            "lyophilisate",
        ),
    ),
    (
        "skin",
        (
            "cream", "ointment", "gel", "lotion", "cutaneous", "shampoo", "scalp", "transdermal",
            "plaster", "patch", "foam",
        ),
    ),
)  # fmt: skip


def route_group(dosage_form: str | None) -> str | None:
    """The group of uses a dosage form belongs to, or None when the form does not say."""
    form = (dosage_form or "").lower()
    if not form:
        return None
    for group, words in _RULES:
        if any(word in form for word in words):
            return group
    return None
