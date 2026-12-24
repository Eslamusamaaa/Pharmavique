// When a person picks another product than the first one offered, the misread name is worth keeping,
// if they agree: the word and the product only. The server checks both the agreement and the word.
import { useEffect, useRef, useState } from 'react';

import type { ScanCandidate, ScanLine } from '@/api/client';
import { getCorrectionConsent, getFeatures, sendCorrection, setCorrectionConsent } from '@/api/me';

export const isCorrection = (line: ScanLine, picked: ScanCandidate | null): picked is ScanCandidate =>
  !!picked && picked.register_number !== line.candidates[0]?.register_number;

export function useCorrections() {
  // undefined: not known, or switched off; null: never asked
  const [agreed, setAgreed] = useState<boolean | null | undefined>(undefined);
  const waiting = useRef<{ name: string; register: string }[]>([]);

  useEffect(() => {
    getFeatures()
      .then((f) => (f.corrections ? getCorrectionConsent().then((r) => setAgreed(r.agreed)) : undefined))
      .catch(() => undefined); // nothing is asked or sent
  }, []);

  const send = (name: string, register: string) => sendCorrection(name, register).catch(() => undefined);

  return {
    ask: agreed === null,
    learn(line: ScanLine, picked: ScanCandidate | null) {
      if (!isCorrection(line, picked)) return;
      if (agreed) send(line.name, picked.register_number);
      else if (agreed === null) waiting.current.push({ name: line.name, register: picked.register_number });
    },
    async answer(yes: boolean) {
      try {
        await setCorrectionConsent(yes);
        setAgreed(yes);
        if (yes) waiting.current.forEach((x) => send(x.name, x.register));
      } catch {
        setAgreed(undefined); // not saved, so it is asked again another time
      }
      waiting.current = [];
    },
  };
}
