// Thin client for the Pharmavique API. The app holds no drug data of its own.
// The address comes from EXPO_PUBLIC_API_URL. On a phone it must be the computer's LAN address
// (for example http://192.168.1.10:8000), not 127.0.0.1.

import { fetch as streamingFetch } from 'expo/fetch';

export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? 'http://127.0.0.1:8000').replace(/\/$/, '');

export type Product = {
  market: string;
  register_number: string;
  trade_name_en: string | null;
  trade_name_ar: string | null;
  ingredients: string[];
  dosage_form_en: string | null;
  dosage_form_ar: string | null;
  marketing_company: string | null;
  listing_status: string;
  legal_status: string | null;
};

export type SearchHit = Product & {
  score: number;
  exact: boolean;
  reasons: { signal: string; rank: number; score: number }[];
};

export type SearchResult = { query: string; count: number; results: SearchHit[]; disclaimer: string };

export type Ingredient = { name: string; strength: string | null; unit: string | null };
export type Price = { amount: string; currency_code: string | null; currency_basis: string };

export type DrugPage = Omit<Product, 'ingredients'> & {
  ingredients: Ingredient[];
  route_en: string | null;
  route_ar: string | null;
  package_type: string | null;
  package_size: number | null;
  shelf_life: string | null;
  storage_en: string | null;
  storage_ar: string | null;
  distribution_site: string | null;
  atc_codes: string[];
  authorization_status: string | null;
  marketing_status: string | null;
  marketing_company_country: string | null;
  manufacturers: { name: string; country: string | null }[];
  price: Price | null;
  price_change: { old_price: Price; new_price: Price; changed_at: string } | null;
  provenance: { source: string | null; source_ref: string | null; fetched_at: string | null; trust: string | null };
  disclaimer: string;
};

export type Verdict = 'equivalent' | 'possible_needs_pharmacist_check' | 'not_equivalent';

export type SameIngredient = {
  register_number: string;
  trade_name_en: string | null;
  trade_name_ar: string | null;
  ingredients: Ingredient[];
  dosage_form_en: string | null;
  dosage_form_ar: string | null;
  marketing_company: string | null;
  price: Price | null;
  verdict: Verdict;
  strength: string;
  form_family: string;
};

/** The picture of a product; the API answers 404 when the drug has none. `close` also accepts the box of
 * another strength or variant of the brand: write next to it that it is approximate. */
export const pictureUrl = (register: string, close = false) =>
  `${API_URL}/v1/products/${encodeURIComponent(register)}/picture${close ? '?close=true' : ''}`;

// Where the signed-in account's access token comes from (set by `@/api/auth`, which imports this
// module, so the dependency is handed in instead of imported). Requests that run a model send it.
let tokenSource: () => Promise<string | null> = async () => null;
export function setTokenSource(source: () => Promise<string | null>): void {
  tokenSource = source;
}

async function authHeader(): Promise<Record<string, string>> {
  const token = await tokenSource();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
    readonly detail: string = '',
    // A failed question that was saved: the app shows it in that conversation with "try again".
    readonly conversationId: string | null = null,
  ) {
    super(message);
  }
}

/** Why a request never got an answer, short enough to show on screen. */
const reason = (error: unknown) => (error instanceof Error ? error.message : String(error)).slice(0, 160);

async function getJson<T>(path: string, signal?: AbortSignal, headers: Record<string, string> = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { signal, headers: { Accept: 'application/json', ...headers } });
  } catch (error) {
    if ((error as Error).name === 'AbortError') throw error;
    throw new ApiError('network', null, reason(error));
  }
  if (!response.ok) throw new ApiError(`http ${response.status}`, response.status);
  return (await response.json()) as T;
}

export function searchDrugs(q: string, signal?: AbortSignal, limit = 20): Promise<SearchResult> {
  const params = new URLSearchParams({ q, limit: String(limit) });
  return getJson<SearchResult>(`/v1/search?${params.toString()}`, signal);
}

/** The name search did not find what was typed: nothing, or only look-alikes (the server's rule). */
export const STRONG_SCORE = 0.8;
export const isWeak = (hits: SearchHit[]): boolean =>
  !hits.length || (!hits.some((h) => h.exact) && Math.max(...hits.map((h) => h.score)) < STRONG_SCORE);

/** "web": a health site (`source`) names the product's active ingredient (`ingredient`). */
export type SmartHit = Product & { why: 'name' | 'web'; ingredient: string | null; source: number | null };

export type SmartSearchResult = {
  query: string;
  mode: 'quick' | 'smart';
  count: number;
  results: SmartHit[];
  sources: { number: number; title: string; url: string }[];
  not_in_registry: string[];
  note: string | null;
  /** the model failed or timed out: the results are only the closest names */
  busy?: boolean;
  disclaimer: string;
};

/** For a need ("دواء للحموضة") or a foreign brand: a model reads health sites for the active
 * ingredients and searches the registry by them. Needs a signed-in account. */
export async function smartSearch(q: string, signal?: AbortSignal, limit = 20): Promise<SmartSearchResult> {
  const params = new URLSearchParams({ q, limit: String(limit) });
  return getJson<SmartSearchResult>(`/v1/search/smart?${params.toString()}`, signal, await authHeader());
}

export function getDrugPage(registerNumber: string, signal?: AbortSignal): Promise<DrugPage> {
  return getJson<DrugPage>(`/v1/products/${encodeURIComponent(registerNumber)}/details`, signal);
}

export function getSameIngredient(
  registerNumber: string,
  signal?: AbortSignal,
): Promise<{ count: number; results: SameIngredient[] }> {
  return getJson(`/v1/products/${encodeURIComponent(registerNumber)}/same-ingredient?limit=30`, signal);
}

/** Drugs whose names are spelled or sound alike. A warning to double-check, never advice. */
export type SimilarNames = {
  register_number: string;
  count: number;
  results: {
    register_number: string;
    trade_name_en: string | null;
    trade_name_ar: string | null;
    level: 'high' | 'medium';
    reasons: string[];
    scripts: string[];
    same_ingredients: boolean;
    ingredients: string[];
  }[];
  shown_level?: 'high' | 'all'; // only the strong matches by default
  hidden_weaker?: number; // weaker matches (only spelled alike) that are not shown
  reviewed: boolean;
  note: string;
};

export function getSimilarNames(registerNumber: string, signal?: AbortSignal): Promise<SimilarNames> {
  return getJson<SimilarNames>(`/v1/products/${encodeURIComponent(registerNumber)}/similar-names?limit=6`, signal);
}

export type NameWarnings = {
  items: {
    register_number: string;
    look_alikes: { register_number: string; trade_name_en: string | null; trade_name_ar: string | null; ingredients: string[] }[];
  }[];
  not_checked: string[];
};

/** For one page of results: names easily mixed up with these, of medicines with other ingredients. */
export function getNameWarnings(registerNumbers: string[], signal?: AbortSignal): Promise<NameWarnings> {
  const params = new URLSearchParams(registerNumbers.slice(0, 30).map((n) => ['register_numbers', n]));
  return getJson<NameWarnings>(`/v1/similar-names?${params.toString()}`, signal);
}

/** Two drugs side by side; the verdict is computed by our rules, never chosen by a model. */
export type CompareSide = {
  register_number: string;
  trade_name_en: string | null;
  trade_name_ar: string | null;
  ingredients: Ingredient[];
  dosage_form_en: string | null;
  dosage_form_ar: string | null;
  route_en: string | null;
  marketing_company: string | null;
  manufacturers: string[];
  legal_status: string | null;
  listing_status: string;
  authorization_status: string | null;
  marketing_status: string | null;
  price: Price | null;
};

export type Compare = {
  a: CompareSide;
  b: CompareSide;
  verdict: Verdict;
  strength: string;
  form_family: string;
  differences: string[];
};

export function getCompare(a: string, b: string, signal?: AbortSignal): Promise<Compare> {
  return getJson<Compare>(`/v1/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`, signal);
}

/** A drug's place on SFDA's shortage list, with the products that share its ingredients. */
export type Shortage = {
  register_number: string;
  // possibly_listed: the list names the brand with no strength or form, so it may be another product
  status: 'listed_in_shortage' | 'possibly_listed' | 'resolved' | 'not_listed';
  items: {
    list_name: string;
    availability: string | null;
    confidence: 'matched' | 'possible';
    why: string | null;
    trade_names: string[];
    source_ref: string;
    fetched_at: string | null;
  }[];
  substitutes: (SameIngredient & { also_on_shortage_list: boolean })[];
  note: string;
};

export function getShortage(registerNumber: string, signal?: AbortSignal): Promise<Shortage> {
  return getJson<Shortage>(`/v1/products/${encodeURIComponent(registerNumber)}/shortage`, signal);
}

export function displayName(p: { trade_name_ar: string | null; trade_name_en: string | null; register_number: string }) {
  return p.trade_name_ar || p.trade_name_en || p.register_number;
}

const UNIT_AR: Record<string, string> = { mg: 'ملجم', mcg: 'ميكروجرام', g: 'جم', ml: 'مل', iu: 'وحدة دولية' };

export function unitAr(unit: string | null): string {
  if (!unit) return '';
  return unit
    .split('/')
    .map((u) => UNIT_AR[u.trim().toLowerCase()] ?? u)
    .join(' / ');
}

export function ingredientsText(ingredients: Ingredient[], between = '\n'): string {
  return ingredients.map((i) => `${i.name}${i.strength ? ` ${i.strength} ${unitAr(i.unit)}` : ''}`).join(between);
}

/** Plain lowercase text without Arabic diacritics or tatweel, for factual "matched on" hints. */
export function fold(text: string): string {
  return text
    .toLowerCase()
    .replace(/[ً-ْـ]/g, '')
    .replace(/[إأآ]/g, 'ا')
    .replace(/ى/g, 'ي')
    .replace(/ة/g, 'ه')
    .trim();
}

export function friendlyError(e: unknown): string {
  const status = e instanceof ApiError ? e.status : null;
  if (status === null) {
    const detail = e instanceof ApiError && e.detail ? `\n${e.detail}` : '';
    // the hosted app: no hints about a local network
    if (!/^https?:\/\/(localhost|127\.|10\.|192\.168\.)/.test(API_URL)) {
      return 'ما قدرت أوصل للسيرفر. تأكد من الإنترنت وجرّب مرة ثانية.';
    }
    return `ما قدرت أوصل للسيرفر. تأكد أن الـ API شغال وأن الجوال على نفس الشبكة.\n(${API_URL})${detail}`;
  }
  if (status === 401) return 'سجّل دخولك عشان تستخدم هالخدمة.';
  if (status === 404) return 'هذا الدواء غير موجود في السجل.';
  if (status === 429) return 'المساعد مشغول لحظات. جرّب مرة ثانية بعد ثواني.';
  if (status === 502) return 'خدمة قراءة الصور مشغولة الحين. جرّب مرة ثانية بعد شوي، أو اكتب اسم الدواء.';
  return `السيرفر رجّع خطأ (${status}).`;
}

// ---- assistant, voice and scan --------------------------------------------------------------
export type Level = 'patient' | 'pharmacist' | 'clinical';

/** How far a piece of data can be trusted (ADR-020 trust grades, owner's decision 2026-11-25). */
export type TrustGrade = 'official_sa' | 'official_foreign' | 'unverified';

export type AssistantCitation = {
  number: number;
  source_id: string;
  title: string;
  url: string | null;
  kind: 'catalog' | 'document' | 'sfda_site' | 'web' | string;
  published: string | null;
  trust_grade?: TrustGrade;
  trust_label_ar?: string;
};

export type AssistantAnswer = {
  answer: string;
  citations: AssistantCitation[];
  grounded: boolean;
  web: boolean; // pages from the open web are cited: unverified (ADR-017)
  general: boolean;
  urgent: boolean;
  refused: boolean;
  level: Level;
  tools_used: string[];
  history_check?: import('@/api/me').HistoryCheck | null; // only when I asked to use my medicines
  // The saved conversation (signed in); the app sends it back to continue the conversation.
  conversation_id?: string | null;
  new_conversation?: boolean; // the first answer of a new conversation: ask for its title
  disclaimer?: string;
};

export type ScanCandidate = {
  register_number: string;
  trade_name_ar: string | null;
  trade_name_en: string | null;
  score: number;
  ingredients: Ingredient[];
  dosage_form_ar: string | null;
  dosage_form_en: string | null;
  from_people?: boolean; // offered because people chose it for the same misread name
};

/** What tells apart the products that share a name (six are called ZOVIRAX): strength and form. */
export function candidateDetails(cand: ScanCandidate): string {
  return [ingredientsText(cand.ingredients, ' + '), cand.dosage_form_ar ?? cand.dosage_form_en].filter(Boolean).join(' · ');
}

export type ScanLine = {
  raw_text: string;
  name: string;
  strength: string | null;
  form: string | null;
  dose: string | null;
  needs_review: boolean;
  // "uncertain": the name was not matched with confidence, so the app asks instead of guessing.
  // A server that does not send it is treated as uncertain (the safe side).
  confidence?: 'confident' | 'uncertain';
  // the name is sure and what was read leaves one product; otherwise the person picks which one
  one_match?: boolean;
  candidates: ScanCandidate[];
};

export const isUncertain = (line: ScanLine | undefined): boolean => !line || line.confidence !== 'confident';

export type ScanResult = { kind: 'box' | 'prescription' | 'shelf'; status: 'needs_review' | 'nothing_read'; lines: ScanLine[] };

async function postJson<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...(await authHeader()) },
      body: JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error).name === 'AbortError') throw error;
    throw new ApiError('network', null, reason(error));
  }
  if (!response.ok) {
    const saved = response.headers.get('X-Conversation-Id');
    throw new ApiError(`http ${response.status}`, response.status, '', saved);
  }
  const data = (await response.json()) as T;
  // A slow answer is streamed (blank bytes keep the phone's connection alive), so a failure that
  // comes late arrives as a 200 whose body is { error: { status, detail, conversation_id? } }.
  const late = (data as { error?: { status?: unknown; conversation_id?: unknown } } | null)?.error;
  if (late && typeof late.status === 'number') {
    const saved = typeof late.conversation_id === 'string' ? late.conversation_id : null;
    throw new ApiError(`http ${late.status}`, late.status, '', saved);
  }
  return data;
}

/** A file picked or recorded on the device, as multipart form data (native and web). */
async function fileField(uri: string, name: string, type: string): Promise<Blob | { uri: string; name: string; type: string }> {
  if (uri.startsWith('blob:') || uri.startsWith('data:') || uri.startsWith('http')) {
    return await (await fetch(uri)).blob();
  }
  // Expo's fetch cannot send React Native's `{ uri, name, type }` object ("Unsupported FormDataPart
  // implementation"); it reads a file through `bytes()`, which expo-file-system's File provides.
  const { File } = await import('expo-file-system');
  return new File(uri) as unknown as { uri: string; name: string; type: string };
}

/** Vercel refuses a request body above about 4.5 MB, and a phone photo can be bigger: on the web a
 * large picture is shrunk (longest side 1800 px, JPEG) before it is sent. Text on a box stays readable. */
const MAX_UPLOAD_BYTES = 1_500_000;
const MAX_SIDE = 1800;

async function shrinkedImage(blob: Blob): Promise<Blob> {
  if (!blob.type.startsWith('image/') || blob.size <= MAX_UPLOAD_BYTES) return blob;
  if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') return blob;
  try {
    const bitmap = await createImageBitmap(blob);
    const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext('2d')?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const smaller = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.85));
    return smaller && smaller.size < blob.size ? smaller : blob;
  } catch {
    return blob; // an odd format the browser cannot draw: send it as it is
  }
}

export async function postFile<T>(
  path: string,
  field: string,
  uri: string,
  name: string,
  type: string,
  extraHeaders: Record<string, string> = {},
): Promise<T> {
  const form = new FormData();
  let file = await fileField(uri, name, type);
  if (file instanceof Blob && type.startsWith('image/')) {
    const smaller = await shrinkedImage(file);
    if (smaller !== file) name = name.replace(/\.\w+$/, '.jpg');
    file = smaller;
  }
  if (file instanceof Blob) form.append(field, file, name);
  else form.append(field, file as unknown as Blob);
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method: 'POST',
      body: form,
      headers: { Accept: 'application/json', ...(await authHeader()), ...extraHeaders },
    });
  } catch (error) {
    throw new ApiError('network', null, reason(error));
  }
  if (!response.ok) throw new ApiError(`http ${response.status}`, response.status);
  return (await response.json()) as T;
}

export type ConversationTurn = { role: 'user' | 'assistant'; text: string };

export function askAssistant(
  body: {
    question: string;
    level: Level;
    register_number?: string | null;
    spoken?: boolean;
    // earlier turns, oldest first; only read when the conversation is not saved (a guest)
    history?: ConversationTurn[];
    conversation_id?: string | null; // the saved conversation to continue; none starts one
    use_history?: boolean; // compare the drug with my current medicines (signed in)
    person?: string; // whose medicines that means: a family member's id; left out, mine
  },
  signal?: AbortSignal,
): Promise<AssistantAnswer> {
  return postJson<AssistantAnswer>('/v1/assistant/ask', body, signal);
}

/** The same question as `askAssistant`, with each step the server takes reported while it works
 * ("looking up Panadol", "reading the leaflets", "checking the answer"). The answer itself arrives
 * once, after every check. Where the platform cannot read a streamed body, it asks the plain way. */
export async function askAssistantStream(
  body: Parameters<typeof askAssistant>[0],
  onStep: (label: string) => void,
  signal?: AbortSignal,
): Promise<AssistantAnswer> {
  let response: Awaited<ReturnType<typeof streamingFetch>>;
  try {
    response = await streamingFetch(`${API_URL}/v1/assistant/ask/stream`, {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream', ...(await authHeader()) },
      body: JSON.stringify(body),
    });
  } catch (error) {
    if ((error as Error).name === 'AbortError') throw error;
    throw new ApiError('network', null, reason(error));
  }
  if (response.status === 404) return askAssistant(body, signal); // an older server
  if (!response.ok) {
    throw new ApiError(`http ${response.status}`, response.status, '', response.headers.get('X-Conversation-Id'));
  }
  const reader = response.body?.getReader();
  if (!reader) return askAssistant(body, signal);
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (value) buffer += decoder.decode(value, { stream: true });
    let end = buffer.indexOf('\n\n');
    while (end >= 0) {
      const event = readEvent(buffer.slice(0, end));
      buffer = buffer.slice(end + 2);
      end = buffer.indexOf('\n\n');
      if (!event) continue;
      if (event.name === 'step') onStep(String((event.data as { label?: unknown }).label ?? ''));
      if (event.name === 'answer') return event.data as AssistantAnswer;
      if (event.name === 'error') {
        const failure = event.data as { status?: number; conversation_id?: string };
        throw new ApiError(`http ${failure.status ?? 500}`, failure.status ?? 500, '', failure.conversation_id ?? null);
      }
    }
    if (done) throw new ApiError('network', null, 'the answer stream ended early');
  }
}

/** One server-sent event: `event:` and `data:` lines; lines starting with ':' only keep it alive. */
function readEvent(block: string): { name: string; data: unknown } | null {
  let name = 'message';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) name = line.slice(6).trim();
    else if (line.startsWith('data:')) data.push(line.slice(5).trim());
  }
  if (!data.length) return null;
  try {
    return { name, data: JSON.parse(data.join('\n')) };
  } catch {
    return null;
  }
}

export function transcribeAudio(uri: string): Promise<{ text: string }> {
  const name = uri.endsWith('.webm') ? 'question.webm' : 'question.m4a';
  return postFile('/v1/voice/transcribe', 'audio', uri, name, name.endsWith('webm') ? 'audio/webm' : 'audio/m4a');
}

/** A one-time link to the spoken text (Saudi Arabic voice), ready for the audio player. */
export async function speakLink(text: string): Promise<string> {
  const { url } = await postJson<{ url: string; media_type: string }>('/v1/voice/speak', { text, as_link: true });
  return `${API_URL}${url}`;
}

/** The drug name inside a spoken request ("أبغى بنادول" -> "بنادول"), to search for. */
export function extractDrugName(text: string): Promise<{ query: string; name: string | null; understood: boolean }> {
  return postJson('/v1/voice/drug-name', { text });
}

export function scanImage(uri: string, mimeType: string, kind: 'box' | 'prescription'): Promise<ScanResult> {
  const name = mimeType === 'image/png' ? 'scan.png' : mimeType === 'image/webp' ? 'scan.webp' : 'scan.jpg';
  return postFile(`/v1/recognition/scan?kind=${kind}`, 'image', uri, name, mimeType);
}

// ---- barcodes ----------------------------------------------------------------------------------
export type BarcodeMatch = {
  gtin: string;
  // "possible": one person said so; "confirmed": two or more agree. Neither comes from SFDA.
  status: 'unknown' | 'possible' | 'confirmed';
  product: Product | null;
};

/** Which product a barcode is. Only the product number is sent, never the box's serial number. */
export async function lookUpBarcode(gtin: string): Promise<BarcodeMatch> {
  return getJson<BarcodeMatch>(`/v1/recognition/barcodes/${encodeURIComponent(gtin)}`, undefined, await authHeader());
}

export function confirmBarcode(gtin: string, registerNumber: string): Promise<BarcodeMatch> {
  return postJson<BarcodeMatch>('/v1/recognition/barcodes', { gtin, register_number: registerNumber });
}

export type InteractionFinding = {
  kind: 'interaction' | 'duplicate_ingredient';
  severity: 'major' | 'moderate' | 'minor' | 'unknown' | null; // as the source rates it
  registers: [string, string];
  ingredients: [string, string];
  source: string | null;
  trust_grade?: TrustGrade;
  trust_label_ar?: string;
};

export type InteractionCheck = {
  products: { register_number: string; trade_name_ar: string | null; trade_name_en: string | null; ingredients: string[] }[];
  findings: InteractionFinding[];
  unmatched: { register_number: string; ingredient: string }[]; // ingredients the source cannot judge
  unknown_registers: string[];
  complete: boolean; // always false: "nothing found" is never "safe"
  note: string;
};

export function checkInteractions(registerNumbers: string[], signal?: AbortSignal): Promise<InteractionCheck> {
  return postJson<InteractionCheck>('/v1/interactions/check', { register_numbers: registerNumbers }, signal);
}

export type Contraindications = {
  register_number: string;
  items: {
    ingredient: string;
    disease: string;
    text: string;
    source: string;
    trust_grade?: TrustGrade;
    trust_label_ar?: string;
  }[]; // only conditions the label text itself names
  hidden_unverified: number;
  complete: boolean; // always false: a missing record is never a clearance
  note: string;
};

export function getContraindications(registerNumber: string, signal?: AbortSignal): Promise<Contraindications> {
  return getJson<Contraindications>(`/v1/interactions/contraindications/${encodeURIComponent(registerNumber)}`, signal);
}

export type SourceInfo = {
  id: string;
  name_ar: string;
  name_en: string;
  grade: TrustGrade;
  grade_label_ar: string;
  cadence_ar: string;
  used_for_ar: string;
  url: string | null;
  records: number | null; // null: unknown, never zero
  last_updated: string | null; // null: unknown
};

export type Sources = {
  generated_at: string;
  grades: { grade: TrustGrade; label_ar: string; label_en: string; meaning_ar: string }[];
  sources: SourceInfo[];
  disclaimer: string;
};

/** Every data source, its trust grade and when it was last updated (public). */
export function getSources(signal?: AbortSignal): Promise<Sources> {
  return getJson<Sources>('/v1/sources', signal);
}
