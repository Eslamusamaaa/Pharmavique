// Accounts: sign up, sign in, keep the session fresh, sign out, delete the account.
// The refresh token lives in the device's secure storage (Keychain or Keystore), never in plain
// storage. The short-lived access token stays in memory and is renewed with the refresh token.

import { API_URL, setTokenSource } from '@/api/client';
import { readToken, writeToken } from '@/lib/token-storage';

export type AccountRole = 'patient' | 'pharmacist' | 'company' | 'operator';

export type Account = {
  id: string;
  email: string;
  role: AccountRole;
  tenant_id: string | null;
  email_verified: boolean;
  email_notifications: boolean; // may we email them about their saved medicines
  role_review?: 'not_needed' | 'pending' | 'verified' | 'rejected'; // pharmacist and company accounts
};

type SessionBody = { access_token: string; refresh_token: string; expires_in: number; user: Account };

export class AuthError extends Error {
  constructor(
    public kind:
      | 'wrong_login'
      | 'email_taken'
      | 'invalid'
      | 'unavailable'
      | 'network'
      | 'expired'
      | 'email_not_verified'
      | 'wrong_code'
      | 'code_locked'
      | 'unknown',
    public detail?: string,
  ) {
    super(kind);
  }
}

const REFRESH_KEY = 'pharmavique.refresh.v1';
const SKEW_MS = 30_000; // renew a little before the token really expires

let access: { token: string; expiresAt: number } | null = null;
let current: Account | null | undefined; // undefined: not read from storage yet
const listeners = new Set<(a: Account | null) => void>();

function publish(account: Account | null) {
  current = account;
  listeners.forEach((l) => l(account));
}

export function subscribe(listener: (a: Account | null) => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const readRefresh = () => readToken(REFRESH_KEY);
const saveRefresh = (token: string | null) => writeToken(REFRESH_KEY, token);

async function post(path: string, body: unknown, token?: string): Promise<Response> {
  try {
    return await fetch(`${API_URL}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: JSON.stringify(body),
    });
  } catch {
    throw new AuthError('network');
  }
}

async function readError(response: Response): Promise<string | undefined> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    return typeof body.detail === 'string' ? body.detail : undefined;
  } catch {
    return undefined;
  }
}

async function adopt(response: Response): Promise<Account> {
  if (!response.ok) {
    const detail = await readError(response);
    if (response.status === 401) throw new AuthError('wrong_login', detail);
    if (response.status === 403 && detail === 'email_not_verified') throw new AuthError('email_not_verified', detail);
    if (response.status === 400) throw new AuthError('wrong_code', detail);
    if (response.status === 429) throw new AuthError('code_locked', detail);
    if (response.status === 409) throw new AuthError('email_taken', detail);
    if (response.status === 422) throw new AuthError('invalid', detail);
    if (response.status === 503) throw new AuthError('unavailable', detail);
    throw new AuthError('unknown', detail);
  }
  const session = (await response.json()) as SessionBody;
  access = { token: session.access_token, expiresAt: Date.now() + session.expires_in * 1000 - SKEW_MS };
  await saveRefresh(session.refresh_token);
  publish(session.user);
  return session.user;
}

/** Creates the account and emails a code. There is no session until the code is entered. */
export async function signUp(
  email: string,
  password: string,
  role: Exclude<AccountRole, 'operator'>,
): Promise<{ email: string }> {
  const response = await post('/v1/auth/register', { email, password, role });
  if (!response.ok) {
    const detail = await readError(response);
    if (response.status === 409) throw new AuthError('email_taken', detail);
    if (response.status === 422) throw new AuthError('invalid', detail);
    if (response.status === 503) throw new AuthError('unavailable', detail);
    throw new AuthError('unknown', detail);
  }
  return { email: ((await response.json()) as { email: string }).email };
}

/** The emailed code confirms the address and opens the first session. */
export async function verifyEmail(email: string, code: string): Promise<Account> {
  return adopt(await post('/v1/auth/verify-email', { email, code: code.trim() }));
}

/** Ask for a new code. The answer is always the same, so it never says whether an account exists. */
export async function resendCode(email: string): Promise<void> {
  await post('/v1/auth/resend-code', { email });
}

/** Email a code to choose a new password. The answer is always the same, so it never says whether an account exists. */
export async function forgotPassword(email: string): Promise<void> {
  const response = await post('/v1/auth/forgot-password', { email: email.trim() });
  if (response.status === 503) throw new AuthError('unavailable');
}

/** The emailed code sets the new password, ends the old sessions and signs in. */
export async function resetPassword(email: string, code: string, newPassword: string): Promise<Account> {
  return adopt(await post('/v1/auth/reset-password', { email: email.trim(), code: code.trim(), new_password: newPassword }));
}

/** Switch notification emails on or off for the signed-in account. */
export async function setEmailNotifications(enabled: boolean): Promise<void> {
  const token = await accessToken();
  if (!token) throw new AuthError('expired');
  let response: Response;
  try {
    response = await fetch(`${API_URL}/v1/auth/me/notifications`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ email: enabled }),
    });
  } catch {
    throw new AuthError('network');
  }
  if (!response.ok) throw new AuthError('unknown', await readError(response));
  if (current) publish({ ...current, email_notifications: enabled });
}

export async function signIn(email: string, password: string): Promise<Account> {
  return adopt(await post('/v1/auth/login', { email, password }));
}

let renewing: Promise<Account | null> | null = null;

/** Renews the session with the stored refresh token; null when there is none. One renewal at a time,
 * shared by every caller: a refresh token works once, and the server takes a second use for a stolen
 * token and ends every session of the account. */
function renew(): Promise<Account | null> {
  renewing ??= (async () => {
    const refresh = await readRefresh();
    return refresh ? await adopt(await post('/v1/auth/refresh', { refresh_token: refresh })) : null;
  })().finally(() => {
    renewing = null;
  });
  return renewing;
}

/** Restore the account from the stored refresh token when the app opens. */
export async function restore(): Promise<Account | null> {
  if (current !== undefined) return current;
  const refresh = await readRefresh();
  if (!refresh) {
    publish(null);
    return null;
  }
  try {
    return await renew();
  } catch (error) {
    if (error instanceof AuthError && error.kind === 'network') {
      current = null; // offline: stay signed out for now, keep the stored token for the next start
      return null;
    }
    await saveRefresh(null);
    publish(null);
    return null;
  }
}

export async function signOut(): Promise<void> {
  const refresh = await readRefresh();
  access = null;
  await saveRefresh(null);
  publish(null);
  if (refresh) await post('/v1/auth/logout', { refresh_token: refresh }).catch(() => undefined);
}

/** A valid access token, renewed first when it is about to expire. Null when signed out. */
export async function accessToken(): Promise<string | null> {
  if (access && Date.now() < access.expiresAt) return access.token;
  try {
    if (!(await renew())) return null;
  } catch {
    return null;
  }
  return access?.token ?? null;
}

export async function deleteAccount(): Promise<void> {
  const token = await accessToken();
  if (!token) throw new AuthError('expired');
  let response: Response;
  try {
    response = await fetch(`${API_URL}/v1/auth/me`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } });
  } catch {
    throw new AuthError('network');
  }
  if (!response.ok) throw new AuthError('unknown', await readError(response));
  access = null;
  await saveRefresh(null);
  publish(null);
}

export function arabicAuthError(error: unknown): string {
  if (!(error instanceof AuthError)) return 'صار خطأ. جرّب مرة ثانية.';
  switch (error.kind) {
    case 'wrong_login':
      return 'الإيميل أو كلمة المرور غير صحيحة';
    case 'email_taken':
      return 'هذا الإيميل عليه حساب بالفعل. جرّب تسجيل الدخول';
    case 'invalid':
      return 'اكتب إيميل صحيح وكلمة مرور من 10 حروف على الأقل';
    case 'unavailable':
      return 'الحسابات غير مفعّلة على السيرفر للحين';
    case 'network':
      return 'ما قدرت أوصل للسيرفر. تأكد من الإنترنت';
    case 'expired':
      return 'انتهت الجلسة. سجّل الدخول مرة ثانية';
    case 'email_not_verified':
      return 'لازم تأكّد الإيميل أول بالرمز اللي أرسلناه لك';
    case 'wrong_code':
      return 'الرمز غير صحيح أو انتهت صلاحيته';
    case 'code_locked':
      return 'أخطأت في الرمز مرات كثيرة. اطلب رمز جديد';
    default:
      return 'صار خطأ. جرّب مرة ثانية.';
  }
}

// Requests that run a model (assistant, scans, voice) carry the account's token.
setTokenSource(accessToken);
