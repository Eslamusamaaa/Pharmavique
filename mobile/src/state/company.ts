// The company a company account follows, chosen once and kept on this device (like the role). It only
// decides what the company screens open on: every company's registry rows are open to the account.
import AsyncStorage from '@react-native-async-storage/async-storage';
import { useEffect, useState } from 'react';

const KEY = 'pharmavique.company.v1';
const listeners = new Set<(name: string | null) => void>();
let cache: string | null | undefined;

async function load(): Promise<string | null> {
  if (cache !== undefined) return cache;
  try {
    cache = (await AsyncStorage.getItem(KEY)) || null;
  } catch {
    cache = null;
  }
  return cache;
}

export async function saveCompany(name: string) {
  cache = name;
  listeners.forEach((l) => l(name));
  try {
    await AsyncStorage.setItem(KEY, name);
  } catch {
    // storage is a convenience: the choice then lasts until the app closes
  }
}

/** `ready` turns true once the saved choice has been read; `company` is null until one is made. */
export function useCompany() {
  const [company, setCompany] = useState<string | null>(cache ?? null);
  const [ready, setReady] = useState(cache !== undefined);
  useEffect(() => {
    let alive = true;
    load().then((name) => {
      if (!alive) return;
      setCompany(name);
      setReady(true);
    });
    listeners.add(setCompany);
    return () => {
      alive = false;
      listeners.delete(setCompany);
    };
  }, []);
  return { company, ready };
}
