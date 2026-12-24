"""The email that tells someone what changed for their saved medicines.

It states what SFDA changed or published (a price, a withdrawal, a shortage, a safety notice) and
nothing about what to do, or it repeats a date the person wrote themselves (their box expires, buy
again). Arabic first, English below. It carries no allergy, no list of medicines
beyond the ones the alerts are about, and an unsubscribe link.
"""

from collections.abc import Mapping, Sequence

from pharmavique.shared_kernel.email import EmailMessage
from pharmavique.watchlist.domain.model import Alert, AlertKind

MAX_LINES = 20
_REMINDERS = {
    AlertKind.EXPIRY_SOON: ("تاريخ انتهاء العلبة", "the box expires on"),
    AlertKind.BUY_AGAIN_SOON: ("تاريخ الشراء اللي سجلته", "you planned to buy it again on"),
}

_AR = {
    AlertKind.WITHDRAWN: "انسحب من سجل الهيئة",
    AlertKind.RELISTED: "رجع لسجل الهيئة",
    AlertKind.SHORTAGE: "الهيئة أضافته لقائمة نقص الأدوية",
    AlertKind.SHORTAGE_RESOLVED: "الهيئة تقول إن نقصه انتهى",
    AlertKind.SAFETY_NOTICE: "الهيئة نشرت تنبيه سلامة يذكره",
}
_EN = {
    AlertKind.WITHDRAWN: "was withdrawn from the SFDA registry",
    AlertKind.RELISTED: "is listed in the SFDA registry again",
    AlertKind.SHORTAGE: "was added to SFDA's drug shortage list",
    AlertKind.SHORTAGE_RESOLVED: "is no longer short, according to SFDA",
    AlertKind.SAFETY_NOTICE: "is named in a new SFDA safety notice",
}


def _price(alert: Alert) -> tuple[str, str] | None:
    old, new = alert.details.get("old_price"), alert.details.get("new_price")
    if not old or not new:
        return None
    currency = alert.details.get("currency_code") or ""
    return f"{old} → {new} {currency}".strip(), alert.details.get("currency_basis") or ""


def _line(alert: Alert, name: str) -> tuple[str, str]:
    if alert.kind in _REMINDERS:
        ar, en = _REMINDERS[alert.kind]
        day = alert.details.get("date") or ""
        return f"{name}: {ar} {day}", f"{name}: {en} {day}"
    if alert.kind is AlertKind.PRICE_CHANGED:
        price = _price(alert)
        change = price[0] if price else ""
        basis = " (العملة افتراض منّا)" if price and price[1] == "owner_assumption" else ""
        basis_en = " (currency assumed by us)" if price and price[1] == "owner_assumption" else ""
        return (f"{name}: تغيّر السعر {change}{basis}", f"{name}: price changed {change}{basis_en}")
    ar, en = _AR[alert.kind], _EN[alert.kind]
    if alert.kind is AlertKind.SAFETY_NOTICE and alert.details.get("about") == "substance":
        ar = "الهيئة نشرت تنبيه سلامة عن مادة فعالة فيه"
        en = "contains a substance named in a new SFDA safety notice"
    elif alert.details.get("list_name") == "drugs-circulars":
        ar = "الهيئة نشرت تعميم سحب أو تحذير يذكره"
        en = "is named in a new SFDA recall or warning circular"
    title, url = alert.details.get("title"), alert.details.get("source_url")
    about = f" ({title})" if title else ""
    link = f"\n  {url}" if url and url.startswith("https://www.sfda.gov.sa/") else ""
    return (
        f"{name}: {ar}{about}{link}",
        f"{name} {en}{about}{link}",
    )


def build_digest(
    to: str,
    alerts: Sequence[Alert],
    names: Mapping[str, str],
    unsubscribe_url: str | None,
) -> EmailMessage:
    shown = list(alerts)[:MAX_LINES]
    more = len(alerts) - len(shown)
    ar_lines, en_lines = [], []
    for alert in shown:
        name = names.get(alert.register_number, alert.register_number)
        if alert.member_label:  # whose medicine it is, as the person named them
            name = f"{name} ({alert.member_label})"
        ar, en = _line(alert, name)
        ar_lines.append(f"- {ar}")
        en_lines.append(f"- {en}")
    if more > 0:
        ar_lines.append(f"- وفيه {more} تنبيه ثاني في التطبيق")
        en_lines.append(f"- and {more} more in the app")
    from_you = sum(a.kind in _REMINDERS for a in alerts)
    if from_you == len(alerts):
        source_ar, source_en = (
            "هذا تذكير بتاريخ سجلته أنت",
            "This is a reminder of a date you wrote",
        )
    elif from_you:
        source_ar = "التواريخ سجلتها أنت، والباقي تحديث من سجل الهيئة،"
        source_en = "The dates are the ones you wrote; the rest is from the SFDA registry. This is"
    else:
        source_ar, source_en = "هذا تحديث من سجل الهيئة", "This is an update from the SFDA registry"
    footer_ar = f"{source_ar} وليس نصيحة طبية. اسأل الصيدلي أو الطبيب عن أي دواء تأخذه."
    comma = "" if 0 < from_you < len(alerts) else ","
    footer_en = f"{source_en}{comma} not medical advice. Ask your pharmacist or doctor."
    stop_ar = (
        f"لإيقاف هذه الرسائل: {unsubscribe_url}"
        if unsubscribe_url
        else "لإيقاف هذه الرسائل: حسابي ← التنبيهات بالإيميل في التطبيق."
    )
    stop_en = (
        f"To stop these emails: {unsubscribe_url}"
        if unsubscribe_url
        else "To stop these emails: Account > email notifications in the app."
    )
    text = (
        "تنبيهات على أدويتك المحفوظة في فارماڤيك:\n"
        + "\n".join(ar_lines)
        + f"\n\n{footer_ar}\n{stop_ar}\n\n"
        + "Updates about your saved medicines on Pharmavique:\n"
        + "\n".join(en_lines)
        + f"\n\n{footer_en}\n{stop_en}\n"
    )
    count = len(alerts)
    return EmailMessage(
        to=to,
        subject=f"{count} تنبيه على أدويتك · {count} alert(s) on your medicines",
        text=text,
        unsubscribe_url=unsubscribe_url,
    )
