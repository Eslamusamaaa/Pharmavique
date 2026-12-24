// Whose medicines the app is showing: me, or a family member I added. One choice for every screen, kept
// only while the app is open, and always shown where it matters (`PersonPicker`).
import { useSyncExternalStore } from 'react';

import { restore, subscribe as onAccount, type Account } from '@/api/auth';
import { getFeatures, getPeople, type Member } from '@/api/me';

type State = { on: boolean; people: Member[]; person: Member | null }; // person null: me
const NOBODY: State = { on: false, people: [], person: null };

let state = NOBODY;
let email: string | null = null;
const listeners = new Set<() => void>();

function set(next: State) {
  state = next;
  listeners.forEach((l) => l());
}

/** Someone else's family is never shown after a change of account. */
function belongTo(account: Account | null) {
  if ((account?.email ?? null) === email) return;
  email = account?.email ?? null;
  set(NOBODY);
}

onAccount(belongTo);

export async function reloadPeople(): Promise<void> {
  belongTo(await restore()); // on a fresh page the account may not be known yet
  const asked = email;
  if (!asked) return;
  try {
    const on = (await getFeatures()).family;
    const people = on ? (await getPeople()).items : [];
    if (asked === email) set({ on, people, person: people.find((p) => p.id === state.person?.id) ?? null });
  } catch {
    // the list stays as it was: without it only my own medicines can be opened
  }
}

export const selectPerson = (person: Member | null) => set({ ...state, person });

export function usePeople(): State {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
    () => state,
  );
}
