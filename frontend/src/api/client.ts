/**
 * The one place that talks to the server.
 *
 * The access token is kept in memory only. When a request comes back 401 the
 * client renews the session once, through the refresh cookie, and repeats the
 * request. Several requests failing together share a single renewal.
 */

import { t } from "../i18n";
import type { components } from "./schema";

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

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

/** Called when a signed-in user's session can no longer be renewed. */
export function setSessionLostHandler(handler: (() => void) | null): void {
  onSessionLost = handler;
}

async function send(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(`${BASE}${path}`, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError(0, { code: "NETWORK", message: t("error.network") });
  }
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

  let response = await attempt();
  if (response.status === 401 && auth) {
    try {
      await renewSession();
    } catch {
      accessToken = null;
      onSessionLost?.();
      throw await toError(response);
    }
    response = await attempt();
  }
  if (!response.ok) {
    throw await toError(response);
  }
  return response.status === 204 ? (undefined as T) : ((await response.json()) as T);
}

/** A file the server makes, such as a blank template, read with the session like any request. */
export async function apiFile(path: string): Promise<Blob> {
  const attempt = (): Promise<Response> =>
    send(path, {
      headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
    });
  let response = await attempt();
  if (response.status === 401) {
    try {
      await renewSession();
    } catch {
      accessToken = null;
      onSessionLost?.();
      throw await toError(response);
    }
    response = await attempt();
  }
  if (!response.ok) {
    throw await toError(response);
  }
  return response.blob();
}
