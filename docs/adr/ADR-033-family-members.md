# ADR-033: family members inside one account

Status: accepted, 2026-12-24 (Phase 4 plan, wave D, approved by the owner).

## Context

One person often looks after the medicines of a parent or a child. Saved medicines, allergies and alerts belonged to the
account, so a mother's allergy would have been compared with her son's medicines.

## Decision

1. **A member is a label in the account** (`watchlist.members`): no email, no sign-in, no birth date. The app offers relations
   ("Mother") and says a full name is not needed. Up to 8 beside the account holder.
2. **Every medicine, allergy and alert row says whose it is** (`member_id`, null for the holder, so nothing that was saved before
   moved). A foreign key on (account, member) makes the database refuse a member of another account, and deleting a
   member deletes their rows. Row-level security stays on the account.
3. **Checks run within one person.** The code passes a `Person` (account and member) everywhere, never a bare account id, so a
   call that forgets whose medicines it means does not pass the type check.
4. **`?person=<id>` on every address about medicines and allergies.** Left out it is the holder; an id that is not in the
   caller's account is a 404, and never falls back to the holder.
5. **Alerts are one list for the account** and say whose medicine each is about, in the app and in the email. Two people
   with the same medicine get one alert each.
6. The app keeps the chosen person only while it is open, and shows the choice wherever it matters. An answer is drawn only
   under the person it was asked for.
7. `PHARMAVIQUE_FEATURE_FAMILY=false` hides members and refuses `person`; their data stays.

## Applying it

`watchlist_0007` adds the columns and new keys and leaves the old ones, which the version still running names. After the new
version is live, `watchlist_0008` drops the old keys; until then two people cannot save the same medicine. Going back from 0008
deletes the members, because the old keys cannot hold them.

## Consequences

- The label is personal text about someone else. It is sent only to the account's own email, and is part of a comparison
  saved in a conversation, so sharing that conversation shows it.
- The shelf, the conversations and the settings stay the account's.
- One account cannot be read by two people. Sharing a member between accounts is not built.
