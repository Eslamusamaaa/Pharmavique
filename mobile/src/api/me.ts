// The signed-in person's saved medicines, allergies, alerts and digest. Every call carries the access
// token; the API also limits every query to this person's rows.
import { accessToken, AuthError } from '@/api/auth';
import {
  API_URL,
  ApiError,
  postFile,
  type AssistantAnswer,
  type ConversationTurn,
  type Level,
  type Product,
  type ScanResult,
} from '@/api/client';

export type AllergyMatch = { allergy: string; ingredient: string };

export type MedicineStatus = 'current' | 'past';

export type SavedMedicine = {
  register_number: string;
  added_at: string;
  status: MedicineStatus; // the person's own record: taken now, or taken before
  status_changed_at: string | null;
  expires_on: string | null; // "2027-03-31": the person's own box
  buy_again_on: string | null;
  product: Product | null;
  allergy_matches: AllergyMatch[];
};

export type SavedMedicines = { count: number; items: SavedMedicine[]; allergy_note: string };

export type AlertItem = {
  id: string;
  kind: 'price_changed' | 'withdrawn' | 'relisted' | 'shortage' | 'shortage_resolved' | 'safety_notice' | 'expiry_soon' | 'buy_again_soon';
  register_number: string;
  product: Product | null;
  occurred_at: string;
  details: Record<string, string | null>;
  read: boolean;
};

export type Alerts = { unread: number; items: AlertItem[] };

export type Digest = { days: number; counts: Record<string, number>; summary: string; items: AlertItem[] };

export type AllergyCheck = { register_number: string; matches: AllergyMatch[]; checked_allergies: number; note: string };

export async function authed<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const token = await accessToken();
  if (!token) throw new AuthError('expired');
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      signal,
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/json',
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    if ((error as Error).name === 'AbortError') throw error;
    throw new ApiError('network', null, error instanceof Error ? error.message.slice(0, 160) : '');
  }
  if (response.status === 401) throw new AuthError('expired');
  if (!response.ok) {
    let detail = '';
    try {
      const parsed = (await response.json()) as { detail?: unknown };
      if (typeof parsed.detail === 'string') detail = parsed.detail;
    } catch {
      // no body
    }
    throw new ApiError(`http ${response.status}`, response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

export const getSaved = (signal?: AbortSignal) => authed<SavedMedicines>('GET', '/v1/me/medicines', undefined, signal);
export const saveMedicine = (register: string) => authed<void>('PUT', `/v1/me/medicines/${encodeURIComponent(register)}`);
export const removeMedicine = (register: string) => authed<void>('DELETE', `/v1/me/medicines/${encodeURIComponent(register)}`);

export const getAllergies = (signal?: AbortSignal) =>
  authed<{ items: { ingredient: string }[]; note: string }>('GET', '/v1/me/allergies', undefined, signal);
export const addAllergy = (ingredient: string) => authed<void>('PUT', '/v1/me/allergies', { ingredient });
export const removeAllergy = (ingredient: string) =>
  authed<void>('DELETE', `/v1/me/allergies?ingredient=${encodeURIComponent(ingredient)}`);
export const getAllergyCheck = (register: string, signal?: AbortSignal) =>
  authed<AllergyCheck>('GET', `/v1/me/allergy-check/${encodeURIComponent(register)}`, undefined, signal);

export const setMedicineStatus = (register: string, status: MedicineStatus) =>
  authed<void>('PUT', `/v1/me/medicines/${encodeURIComponent(register)}/status`, { status });

/** Only the dates given change; null clears one. */
export const setMedicineDates = (register: string, dates: { expires_on?: string | null; buy_again_on?: string | null }) =>
  authed<void>('PATCH', `/v1/me/medicines/${encodeURIComponent(register)}/dates`, dates);

/** May the names I correct after a scan be kept? null: never asked. A no deletes what was kept. */
export const getCorrectionConsent = () => authed<{ agreed: boolean | null }>('GET', '/v1/recognition/corrections/consent');
export const setCorrectionConsent = (agreed: boolean) =>
  authed<void>('PUT', '/v1/recognition/corrections/consent', { agreed });
/** `nameRead` as the photo was read, not as the person typed it. */
export const sendCorrection = (nameRead: string, register: string) =>
  authed<{ kept: boolean }>('POST', '/v1/recognition/corrections', { name_read: nameRead, register_number: register });

export type HistoryFinding = {
  kind: 'interaction' | 'duplicate_ingredient';
  severity: string | null; // as the source rates it
  source: string | null;
  with_register_number: string;
  with_name: string;
  ingredients: string[];
  about_register_number: string | null;
};

export type HistoryCheck = {
  register_number: string;
  name: string;
  ingredients: string[];
  already_taken: boolean;
  compared_with: { register_number: string; name: string }[];
  findings: HistoryFinding[];
  allergy_matches: AllergyMatch[];
  unmatched_ingredients: string[];
  complete: boolean;
  note: string;
};

export type CurrentInteractions = {
  medicines: { register_number: string; name: string }[];
  findings: HistoryFinding[];
  complete: boolean;
  note: string;
};

export const getHistoryCheck = (register: string, signal?: AbortSignal) =>
  authed<HistoryCheck>('GET', `/v1/me/history/check/${encodeURIComponent(register)}`, undefined, signal);
export const getCurrentInteractions = (signal?: AbortSignal) =>
  authed<CurrentInteractions>('GET', '/v1/me/history/interactions', undefined, signal);

/** Ask about a drug and compare it with my current medicines. The comparison runs on the server;
 * the language model never sees my medicines. */
export const askWithMyMedicines = (
  body: { question: string; level: Level; register_number: string; spoken?: boolean; history?: ConversationTurn[] },
  signal?: AbortSignal,
) => authed<AssistantAnswer>('POST', '/v1/assistant/ask', { ...body, use_history: true }, signal);

export type ShelfItem = { register_number: string; added_at: string; product: Product | null };
export type Shelf = { count: number; items: ShelfItem[]; note: string };

/** Optional features this server has switched on (public). */
export type Features = { shelf_scan: boolean; login_for_ai: boolean; sources_page: boolean; reminders: boolean; corrections: boolean };

// When the server cannot be asked, optional screens stay hidden and a guest is asked to sign in
// (the server refuses a guest anyway while `login_for_ai` is on).
const FEATURES_UNKNOWN: Features = { shelf_scan: false, login_for_ai: true, sources_page: false, reminders: false, corrections: false };

export async function getFeatures(signal?: AbortSignal): Promise<Features> {
  try {
    const response = await fetch(`${API_URL}/v1/features`, { signal, headers: { Accept: 'application/json' } });
    if (!response.ok) return FEATURES_UNKNOWN;
    return { ...FEATURES_UNKNOWN, ...((await response.json()) as Partial<Features>) };
  } catch {
    return FEATURES_UNKNOWN;
  }
}

/** A photo of a shelf: the boxes it proposes, every one for the pharmacist to confirm. */
export async function scanShelfPhoto(uri: string, mimeType: string): Promise<ScanResult> {
  const token = await accessToken();
  if (!token) throw new AuthError('expired');
  const name = mimeType === 'image/png' ? 'shelf.png' : mimeType === 'image/webp' ? 'shelf.webp' : 'shelf.jpg';
  return postFile<ScanResult>('/v1/recognition/scan?kind=shelf', 'image', uri, name, mimeType, {
    Authorization: `Bearer ${token}`,
  });
}

export const getShelf = (signal?: AbortSignal) => authed<Shelf>('GET', '/v1/me/shelf', undefined, signal);
export const confirmShelf = (registerNumbers: string[]) =>
  authed<{ added: number; already_on_the_shelf: number; unknown: string[] }>('POST', '/v1/me/shelf', {
    register_numbers: registerNumbers,
  });
export const removeFromShelf = (register: string) =>
  authed<void>('DELETE', `/v1/me/shelf/${encodeURIComponent(register)}`);

export type ShelfNotice = {
  list_name: string;
  about: 'product' | 'substance';
  title: string | null;
  published: string;
  source_url: string;
};
export type ShelfAlert = {
  register_number: string;
  product: Product;
  withdrawn: boolean;
  shortage: 'listed_in_shortage' | 'possibly_listed' | null;
  notices: ShelfNotice[];
  price_change: {
    old: string;
    new: string;
    currency_code: string | null;
    currency_basis: string;
    changed_at: string;
  } | null;
};
export type ShelfAlerts = { shelf_count: number; count: number; days: number; items: ShelfAlert[] };
export const getShelfAlerts = (signal?: AbortSignal) =>
  authed<ShelfAlerts>('GET', '/v1/me/shelf/alerts', undefined, signal);

export const getAlerts = (signal?: AbortSignal) => authed<Alerts>('GET', '/v1/me/alerts', undefined, signal);
export const markAlertsRead = (alertId?: string) =>
  authed<{ marked: number }>('POST', '/v1/me/alerts/read', alertId ? { alert_id: alertId } : {});
export const getDigest = (days = 7, signal?: AbortSignal) =>
  authed<Digest>('GET', `/v1/me/digest?days=${days}`, undefined, signal);

/** Active ingredient names that start with the text (public; no sign-in needed). */
export async function searchIngredients(q: string, signal?: AbortSignal): Promise<string[]> {
  try {
    const response = await fetch(`${API_URL}/v1/ingredients?q=${encodeURIComponent(q)}&limit=8`, {
      signal,
      headers: { Accept: 'application/json' },
    });
    if (!response.ok) return [];
    return ((await response.json()) as { items: string[] }).items;
  } catch {
    return [];
  }
}

export function arabicMeError(error: unknown): string {
  if (error instanceof AuthError) return 'سجّل الدخول أول';
  if (error instanceof ApiError) {
    if (error.status === 404) return 'هذا الدواء غير موجود في السجل';
    if (error.status === 422) return 'اختر مادة فعالة من القائمة';
    if (error.status === 503) return 'هذي الخدمة غير مفعّلة على السيرفر للحين';
    if (error.status === null) return 'ما قدرت أوصل للسيرفر';
  }
  return 'صار خطأ. جرّب مرة ثانية';
}
