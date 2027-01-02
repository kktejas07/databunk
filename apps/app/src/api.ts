import { clearTokens, loadTokens, saveTokens } from './storage';

export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000').replace(/\/$/, '');

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export type Connection = {
  _id: string;
  provider: 'google_drive' | 'onedrive' | 'dropbox' | 's3' | 'sftp' | 'webdav';
  kind?: 'oauth' | 'aws_role' | 'password';
  access: 'read' | 'full';
  account: string | null;
  status: 'connected' | 'needs_reconnect' | 'pending';
  created_at: string;
};

export type TypeRow = { category: string; files: number; bytes: number; top_extensions: { ext: string; files: number; bytes: number }[] };

export type Health = {
  id: string;
  scanned: { files: number; bytes: number; skipped_google_native: number; no_hash_so_not_compared: number };
  idle_days_setting: number;
  duplicates: { groups: number; extra_copies: number; reclaimable_bytes: number; top: { keep: string; copies: string[]; reclaimable_bytes: number }[] };
  same_name: { groups: number; top: { name: string; verdict: string; paths: string[]; total_bytes: number }[] };
  idle: { total: { files: number; bytes: number }; tiers: Record<string, { files: number; bytes: number }> };
  junk: { files: number; bytes: number };
  by_type: TypeRow[];
  folders: { folder: string; files: number; bytes: number; idle_bytes: number }[];
  migrate_less: { bytes_if_skip_duplicates: number; bytes_if_skip_duplicates_and_idle: number; note: string };
};

let onSignedOut: () => void = () => {};
export const setSignedOutHandler = (fn: () => void) => { onSignedOut = fn; };

async function raw(path: string, init: RequestInit, access?: string): Promise<Response> {
  const request = fetch(`${API_URL}/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(access ? { Authorization: `Bearer ${access}` } : {}), ...(init.headers ?? {}) },
  });
  // The browser's own words here are "Failed to fetch".
  return request.catch(() => { throw new Error('Could not reach Databunk. Check your internet connection and try again.'); });
}

async function readError(r: Response): Promise<ApiError> {
  let msg = `Something went wrong (${r.status})`;
  try {
    const j = await r.json();
    if (typeof j.detail === 'string') msg = j.detail;
    else if (Array.isArray(j.detail) && j.detail[0]?.msg) msg = j.detail[0].msg;
  } catch { /* keep the generic message */ }
  return new ApiError(r.status, msg);
}

let renewing: Promise<string> | null = null;

/** Several requests can be refused at once, but a refresh token works only once: they all wait for the same renewal. */
function renewTokens(refused: string): Promise<string> {
  renewing ??= (async () => {
    const t = await loadTokens();
    if (t && t.access !== refused) return t.access;          // another request already renewed
    const rr = t && await raw('/auth/refresh', { method: 'POST', body: JSON.stringify({ refresh_token: t.refresh }) });
    if (rr && rr.status >= 500) throw await readError(rr);     // the server has a problem: that is no reason to sign the person out
    if (!rr || !rr.ok) { await clearTokens(); onSignedOut(); throw new ApiError(401, 'Please sign in again'); }
    const n = await rr.json();
    await saveTokens({ access: n.access_token, refresh: n.refresh_token });
    return n.access_token as string;
  })().finally(() => { renewing = null; });
  return renewing;
}

/** Calls the API with the saved access token. A refresh token works once, so a refresh replaces both tokens. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const t = await loadTokens();
  if (!t) { onSignedOut(); throw new ApiError(401, 'Please sign in'); }
  let r = await raw(path, init, t.access);
  if (r.status === 401) r = await raw(path, init, await renewTokens(t.access));
  if (!r.ok) throw await readError(r);
  return r.json() as Promise<T>;
}

async function authCall(path: string, body: object): Promise<void> {
  const r = await raw(path, { method: 'POST', body: JSON.stringify(body) });
  if (!r.ok) throw await readError(r);
  const j = await r.json();
  await saveTokens({ access: j.access_token, refresh: j.refresh_token });
}

export async function googleStart(return_to: string, nonce: string): Promise<{ authorize_url: string }> {
  const r = await raw('/auth/google/start', { method: 'POST', body: JSON.stringify({ return_to, nonce }) });
  if (!r.ok) throw await readError(r);
  return r.json();
}
export async function exchangeCode(code: string, nonce: string): Promise<{ access_token: string; refresh_token: string }> {
  const r = await raw('/auth/exchange', { method: 'POST', body: JSON.stringify({ code, nonce }) });
  if (!r.ok) throw await readError(r);
  return r.json();
}

export const signIn = (email: string, password: string) => authCall('/auth/login', { email, password });
export const register = (b: { email: string; password: string; name: string; org_name: string; invite?: string }) => authCall('/auth/register', b);

export const resetPassword = (code: string, password: string) => authCall('/auth/reset', { code, password });
/** The server ends every other sign-in and hands this one new tokens. */
export async function changePassword(current: string, next: string): Promise<void> {
  const t = await api<{ access_token: string; refresh_token: string }>('/auth/password', { method: 'POST', body: JSON.stringify({ current, new: next }) });
  await saveTokens({ access: t.access_token, refresh: t.refresh_token });
}

export async function inviteOnly(): Promise<boolean> {
  const r = await raw('/auth/signup', {});
  if (!r.ok) throw await readError(r);
  return (await r.json()).invite_only;
}

export const listConnections = () => api<Connection[]>('/connections');
export const startConnect = (provider: 'google_drive' | 'onedrive' | 'dropbox', access: Connection['access'], return_to: string, nonce: string) =>
  api<{ authorize_url: string }>('/oauth/start', { method: 'POST', body: JSON.stringify({ provider, access, return_to, nonce }) });
export const finishConnect = (code: string, nonce: string) => api<Connection>('/oauth/finish', { method: 'POST', body: JSON.stringify({ code, nonce }) });

// ---- What can be connected, and the non-sign-in ways to connect ----
export type ProviderInfo = { id: string; label: string; kind: 'oauth' | 'aws_role' | 'password' | 'device'; available: boolean; note: string };
export const listProviders = () => api<ProviderInfo[]>('/providers');
export const s3Start = (b: { bucket: string; prefix: string; region: string; access: Connection['access'] }) =>
  api<{ connection_id: string; template: string }>('/connections/s3/start', { method: 'POST', body: JSON.stringify(b) });
export const s3Verify = (id: string, role_arn: string) =>
  api<Connection>(`/connections/s3/${id}/verify`, { method: 'POST', body: JSON.stringify({ role_arn }) });
export type ServerLogin = { provider: 'sftp' | 'webdav'; access: Connection['access']; host?: string; port?: number; url?: string; username: string; password: string; base_path: string };
export const connectServer = (b: ServerLogin) => api<Connection>('/connections/server', { method: 'POST', body: JSON.stringify(b) });
export const disconnect = (id: string) => api<{ disconnected: boolean; revoked: boolean }>(`/connections/${id}`, { method: 'DELETE' });
export const runHealthCheck = (c: Connection, idle_days: number) =>
  api<Health>('/cloud/health-check', { method: 'POST', body: JSON.stringify({ provider: c.provider, connection_id: c._id, idle_days }) });

// ---- Moving files between two cloud accounts ----
export type Layout = 'keep' | 'by_type' | 'by_type_year';
export type Bucket = { files: number; bytes: number };
export type Plan = {
  status: string;
  summary: { scanned: Bucket; transfer?: Bucket; skip?: Bucket; block?: Bucket; pending_approval?: Bucket; idle_skipped: number; duplicates: number; junk: number };
  preflight: { code: string; blocking: boolean; message: string }[];
};
/** Things in the source that cannot be moved, such as Google Docs that are not converted. */
export type LeftOut = { reason: string; files: number; examples: string[] };
export type LayoutPreview = { layout: Layout; files: number; renamed_to_avoid_clash: number; folders: unknown };
export type Progress = { pending: Bucket; verified: Bucket; failed: Bucket; percent: number; status: string };
export type RelayResult = { verified: number; failed: number; remaining: number; paused_for_quota: boolean; retry_after_seconds: number | null };
export type Report = {
  totals: Record<string, Bucket>;
  recommendations: string[];
  failed_files: { path: string; size: number; reason: string }[];
  left_out?: LeftOut[];
  verification: { verified_files: number; hash_mismatches: number };
  audit: { ok: boolean; head?: string; entries?: number };
};

const post = <T,>(path: string, body?: object) => api<T>(path, { method: 'POST', body: body ? JSON.stringify(body) : undefined });

/** What the server keeps of a move, enough to open its plan again. */
export type Job = {
  id: string; status: string; source_type: string; source_connection_id?: string | null; target_connection_id?: string | null; local_connection_id?: string | null; export_google_native?: boolean;
  totals: Plan['summary']; preflight: Plan['preflight']; left_out?: LeftOut[]; renamed_to_avoid_clash?: number;
};
export const readJob = (id: string) => api<Job>(`/jobs/${id}`);
export const createMoveJob = (from: Connection, to: Connection) =>
  post<{ id: string }>('/jobs', { source_type: 'cloud', source_cloud_provider: from.provider, target_type: 'cloud', cloud_provider: to.provider, target_connection_id: to._id, transport: 'cloud' });
// Google Drive and OneDrive report a checksum for nearly every file. The others report none, so planning reads every file once.
export const needsHashing = (p: Connection['provider']) => p !== 'google_drive' && p !== 'onedrive';
export const scanJob = (id: string, from: Connection, exportGoogle = false) =>
  // Always make a checksum where the provider has none. Otherwise those files (and converted Google Docs) would be left behind.
  post<{ files?: number; left_out?: LeftOut[] }>(`/jobs/${id}/cloud/scan`, { source_connection_id: from._id, hash_missing: true, export_google_native: exportGoogle });
export const analyzeJob = (id: string, skip_idle_days: number | null) => post<Plan>(`/jobs/${id}/analyze`, skip_idle_days ? { skip_idle_days } : {});
export const previewLayout = (id: string, layout: Layout) => post<LayoutPreview>(`/jobs/${id}/organize`, { layout, preview: true });
export const saveLayout = (id: string, layout: Layout) => post<LayoutPreview>(`/jobs/${id}/organize`, { layout, preview: false });
export const approveJob = (id: string) => post<{ status: string }>(`/jobs/${id}/approve`);
export const startJob = (id: string) => post<{ status: string }>(`/jobs/${id}/start`);
export const relayJob = (id: string, from: Connection, to: Connection, exportGoogle = false) =>
  post<RelayResult>(`/jobs/${id}/cloud/relay`, { source_connection_id: from._id, target_connection_id: to._id, confirm_server_relay: true, max_files: 200, export_google_native: exportGoogle });
/** Files of the plan that will not be copied, a page at a time. */
export type LeftBehind = { path: string; size: number; reason: string };
export const leftBehind = (id: string, skip: number, limit: number) => api<{ total: number; files: LeftBehind[] }>(`/jobs/${id}/left-behind?skip=${skip}&limit=${limit}`);
export const jobProgress = (id: string) => api<Progress>(`/jobs/${id}/progress`);
export const finishJob = (id: string) => post<{ status: string; failed_files: number; recommendations: string[] }>(`/jobs/${id}/finish`);
export const readReport = (id: string) => api<Report>(`/jobs/${id}/report`);

// ---- Who is signed in ----
export type Me = { id: string; email: string; name: string | null; role: Role };
export const readMe = () => api<Me>('/auth/me');
export const isAdmin = (r: Role) => r === 'owner' || r === 'admin';

// ---- Team ----
export type Role = 'owner' | 'admin' | 'operator' | 'auditor' | 'user';
export type Member = { id: string; email: string; name: string | null; role: Role; created_at: string | null; sign_in: string[] };
export const listTeam = () => api<Member[]>('/org/users');
export const changeRole = (id: string, role: Exclude<Role, 'owner'>) => api<Member>(`/org/users/${id}/role`, { method: 'PATCH', body: JSON.stringify({ role }) });
export const removeMember = (id: string) => api<{ removed: boolean }>(`/org/users/${id}`, { method: 'DELETE' });
export const addMember = (b: { email: string; name: string; role: Exclude<Role, 'owner'>; password?: string }) =>
  api<Member>('/org/users', { method: 'POST', body: JSON.stringify(b) });

// ---- Copy on the server (keeps going after the app is closed) ----
export type BgRun = { status: 'none' | 'running' | 'paused_quota' | 'cancelling' | 'cancelled' | 'interrupted' | 'failed' | 'done';
  verified?: number; failed?: number; remaining?: number | null; resume_at?: string | null; error?: string | null };
export const startBackground = (id: string, from: Connection, to: Connection, exportGoogle = false) =>
  post<BgRun>(`/jobs/${id}/cloud/relay/background`, { source_connection_id: from._id, target_connection_id: to._id, confirm_server_relay: true, export_google_native: exportGoogle });
export const backgroundStatus = (id: string) => api<BgRun>(`/jobs/${id}/cloud/relay/background`);
export const cancelBackground = (id: string) => api<{ cancelling: boolean }>(`/jobs/${id}/cloud/relay/background`, { method: 'DELETE' });

// ---- Upload from this device ----
export type ManifestFile = { path: string; size: number; sha256: string; mime: string | null; modified_at: string | null };
export type ResumeFile = { file_id: string; path: string; size: number; sha256: string; chunk_count: number };
export const CHUNK_SIZE = 8 * 1024 * 1024;
export const createLocalJob = (to: Connection) =>
  post<{ id: string }>('/jobs', { source_type: 'local', target_type: 'cloud', cloud_provider: to.provider, target_connection_id: to._id, transport: 'cloud', chunk_size: CHUNK_SIZE });
export const sendManifest = (id: string, files: ManifestFile[], final: boolean) => post<{ files: number }>(`/jobs/${id}/manifest`, { files, final });
/** Only one window at a time sends an upload. `w` is a name this window made up for itself; the server refuses any other (423) until it lets go. */
const asWindow = (w: string) => ({ 'X-Upload-Window': w });
export const beginLocalUpload = (id: string, to: Connection, w: string) =>
  post<{ ok: boolean }>(`/jobs/${id}/local/begin`, { target_connection_id: to._id, confirm_server_relay: true, window: w });
/** Lets another window go on at once. `keepalive` lets it arrive while this page is closing. If it is lost, the server waits two minutes. */
export const releaseUpload = (id: string, w: string) => api(`/jobs/${id}/local/release`, { method: 'POST', headers: asWindow(w), keepalive: true }).catch(() => {});
/** Every file of the plan that has not arrived yet. */
export async function filesToSend(id: string): Promise<ResumeFile[]> {
  const all: ResumeFile[] = [];
  for (;;) {
    const r = await api<{ remaining_files: number; files: ResumeFile[] }>(`/jobs/${id}/resume?skip=${all.length}&limit=500`);
    all.push(...r.files);
    if (r.files.length === 0 || all.length >= r.remaining_files) return all;
  }
}
/** Ends an upload without the files that have not arrived. They are named in the report. */
export const giveUpUpload = (id: string, w: string) => api<{ files: number }>(`/jobs/${id}/local/give-up`, { method: 'POST', headers: asWindow(w) });
export const sendChunk = (id: string, fileId: string, index: number, data: Uint8Array, w: string) =>
  api<{ stored: number; state?: 'verified' }>(`/jobs/${id}/local/files/${fileId}/chunks/${index}`, { method: 'PUT', body: data as unknown as BodyInit, headers: { 'Content-Type': 'application/octet-stream', ...asWindow(w) } });
export const finishLocalFile = (id: string, fileId: string, w: string) =>
  api<{ state: 'verified' | 'retry' | 'failed' }>(`/jobs/${id}/local/files/${fileId}/finish`, { method: 'POST', headers: asWindow(w) });

// ---- Moves in progress and finished ----
export type MoveRow = {
  id: string; created_at: string | null; status: string; from: string; to: string | null; from_device: boolean;
  files: { pending: number; verified: number; failed: number }; bytes: { pending: number; verified: number; failed: number }; percent: number;
  needs_approval: number; uploading?: boolean;
  copy: BgRun | null;
};
export const listMoves = () => api<MoveRow[]>('/moves');
export const continueBackground = (id: string) => post<BgRun>(`/jobs/${id}/cloud/relay/background/continue`);

// ---- Devices and pairing ----
export type Device = { id: string; name: string; platform: 'android' | 'ios' | 'windows' | 'macos' | 'linux'; model: string; storage_total: number; storage_free: number };
export type Pairing = { pairing_id: string; status: 'open' | 'claimed'; source_device_id: string; target_device_id: string | null; source_public_key: string | null; target_public_key: string | null; expired: boolean };
export const listDevices = () => api<Device[]>('/devices');
export const registerDevice = (name: string, platform: Device['platform']) => post<Device>('/devices', { name, platform });
export const createPairing = (sourceDeviceId: string, publicKey: string) =>
  post<{ pairing_id: string; code: string; expires_in: number }>('/pairings', { source_device_id: sourceDeviceId, public_key: publicKey });
export const claimPairing = (code: string, targetDeviceId: string, publicKey: string) =>
  post<{ pairing_id: string; source_device_id: string; source_public_key: string | null; target_public_key: string | null }>('/pairings/claim', { code, target_device_id: targetDeviceId, public_key: publicKey });
export const readPairing = (id: string) => api<Pairing>(`/pairings/${id}`);
