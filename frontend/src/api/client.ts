/**
 * The one place that talks to the server.
 *
 * The access token is kept in memory only. When a request comes back 401 the
 * client renews the session once, through the refresh cookie, and repeats the
 * request. Several requests failing together share a single renewal.
 */

import { t } from "../i18n";
import type { components } from "./schema";
import { isKept, keepAnswer, keptAnswer, keptOwner } from "./kept";
import { isGatewayFailure, isReachable, markOutOfReach, markReached, sentNow } from "./reach";

export type Schemas = components["schemas"];
export type Session = Schemas["Session"];

const BASE = "/api/v1";
const SAME_SITE_HEADER = { "X-Requested-With": "XMLHttpRequest" };

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fieldErrors: Record<string, string[]>;
  readonly currentState: Record<string, unknown>;

  constructor(status: number, body: Partial<Schemas["Error"]>) {
    super(body.message ?? t("error.unexpected"));
    this.name = "ApiError";
    this.status = status;
    this.code = body.code ?? "ERROR";
    this.fieldErrors = body.field_errors ?? {};
    this.currentState = body.current_state ?? {};
  }
}

let accessToken: string | null = null;
let renewal: Promise<Session> | null = null;
let onSessionLost: (() => void) | null = null;
let onSessionLocked: ((state: LockState) => void) | null = null;

/** What the server says of a locked session: whose it is, and how it may be opened. */
export interface LockState {
  full_name: string;
  email: string;
  pin_available: boolean;
  pin_length: number | null;
}

/** The server answered that the session is locked (423): its body names the lock. */
export function lockStateOf(error: unknown): LockState | null {
  if (error instanceof ApiError && error.status === 423) {
    return error.currentState as unknown as LockState;
  }
  return null;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

/** Called when a signed-in user's session can no longer be renewed. */
export function setSessionLostHandler(handler: (() => void) | null): void {
  onSessionLost = handler;
}

/** Called when the server says the session is locked, from this tab or another. */
export function setSessionLockedHandler(handler: ((state: LockState) => void) | null): void {
  onSessionLocked = handler;
}

/** A 401 that renewal could not cure: the session is locked, or gone. */
async function renewOrGiveUp(response: Response): Promise<void> {
  try {
    await renewSession();
  } catch (error) {
    accessToken = null;
    const locked = lockStateOf(error);
    if (locked) {
      onSessionLocked?.(locked);
      throw error;
    }
    onSessionLost?.();
    throw await toError(response);
  }
}

/** The token was refused because the session is locked: the page goes behind the lock. */
async function refuseLocked(response: Response): Promise<never> {
  const error = await toError(response);
  accessToken = null;
  onSessionLocked?.(error.currentState as unknown as LockState);
  throw error;
}

async function send(path: string, init: RequestInit): Promise<Response> {
  let response: Response;
  const sent = sentNow();
  try {
    response = await fetch(`${BASE}${path}`, { credentials: "same-origin", ...init });
  } catch {
    markOutOfReach();
    throw new ApiError(0, { code: "NETWORK", message: t("error.network") });
  }
  // Every request says whether the server answers: the connection notice follows them.
  if (isGatewayFailure(response.status)) {
    markOutOfReach();
  } else {
    // An answer that was on its way when the device lost its network does not bring it back.
    markReached(sent);
  }
  return response;
}

/** No answer from the server: the device has no connection, or the gateway cannot reach it. */
export function outOfReach(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || isGatewayFailure(error.status));
}

async function toError(response: Response): Promise<ApiError> {
  let body: Partial<Schemas["Error"]> = {};
  try {
    body = (await response.json()) as Partial<Schemas["Error"]>;
  } catch {
    // A proxy or crash page: no JSON body to read.
  }
  return new ApiError(response.status, body);
}

/** Exchange the refresh cookie for a new session. Concurrent callers share one request. */
export function renewSession(): Promise<Session> {
  renewal ??= (async () => {
    try {
      const response = await send("/auth/refresh/", {
        method: "POST",
        headers: { Accept: "application/json", ...SAME_SITE_HEADER },
      });
      if (!response.ok) {
        throw await toError(response);
      }
      const session = (await response.json()) as Session;
      accessToken = session.access;
      return session;
    } finally {
      renewal = null;
    }
  })();
  return renewal;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH";
  body?: unknown;
  /** False for the few endpoints that work without a session. */
  auth?: boolean;
  /** Adds the header that cookie-driven endpoints require. */
  sameSite?: boolean;
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, auth = true, sameSite = false } = options;

  const form = body instanceof FormData;
  const attempt = (): Promise<Response> => {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (body !== undefined && !form) {
      headers["Content-Type"] = "application/json";
    }
    if (auth && accessToken) {
      headers.Authorization = `Bearer ${accessToken}`;
    }
    if (sameSite) {
      Object.assign(headers, SAME_SITE_HEADER);
    }
    return send(path, {
      method,
      headers,
      // A form carries a file: the browser writes its multipart boundary.
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  };

  // A read the device may keep: answered from its copy while the server is out of reach,
  // without asking a network that is known not to answer.
  const kept = method === "GET" && auth && isKept(path);
  const askedBy = kept ? keptOwner() : null;
  if (kept && !isReachable()) {
    const copy = await keptAnswer(path);
    if (copy) {
      return copy.body as T;
    }
    throw new ApiError(0, { code: "NETWORK", message: t("error.network") });
  }

  let response: Response;
  try {
    response = await attempt();
    if (response.status === 401 && auth) {
      await renewOrGiveUp(response);
      response = await attempt();
    }
  } catch (error) {
    // The request that finds the server gone is answered from the device like the next ones.
    const copy = kept && outOfReach(error) ? await keptAnswer(path) : null;
    if (copy) {
      return copy.body as T;
    }
    throw error;
  }
  if (response.status === 423 && auth) {
    await refuseLocked(response);
  }
  if (!response.ok) {
    const refusal = await toError(response);
    const copy = kept && outOfReach(refusal) ? await keptAnswer(path) : null;
    if (copy) {
      return copy.body as T;
    }
    throw refusal;
  }
  if (response.status === 204) {
    return undefined as T;
  }
  const answer = (await response.json()) as T;
  if (kept) {
    void keepAnswer(path, answer, Date.now(), askedBy);
  }
  return answer;
}

/** A file the server makes, such as a blank template, read with the session like any request. */
export async function apiFile(path: string): Promise<Blob> {
  return (await apiNamedFile(path)).file;
}

/** The name the server gives a file it makes, from `Content-Disposition`, if it gives one. */
function fileName(disposition: string | null): string | undefined {
  return disposition?.match(/filename="([^"]+)"/)?.[1];
}

/** A file the server makes, and the name it gives it: its own day and hour, not the browser's. */
export async function apiNamedFile(path: string): Promise<{ file: Blob; name: string | undefined }> {
  const attempt = (): Promise<Response> =>
    send(path, {
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
    });
  let response = await attempt();
  if (response.status === 401) {
    await renewOrGiveUp(response);
    response = await attempt();
  }
  if (response.status === 423) {
    await refuseLocked(response);
  }
  if (!response.ok) {
    throw await toError(response);
  }
  return { file: await response.blob(), name: fileName(response.headers.get("Content-Disposition")) };
}
