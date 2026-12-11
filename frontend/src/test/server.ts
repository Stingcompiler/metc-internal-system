import { vi } from "vitest";

export interface Call {
  method: string;
  path: string;
  headers: Headers;
  body: unknown;
}

type Handler = (call: Call) => Response | Promise<Response>;

export function json(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function apiError(
  status: number,
  code: string,
  message: string,
  fieldErrors: Record<string, string[]> = {},
): Response {
  return json({ code, message, field_errors: fieldErrors, current_state: {} }, status);
}

/** Replaces fetch with a route table and records every call the app makes. */
export function fakeServer() {
  const routes = new Map<string, Handler>();
  const calls: Call[] = [];

  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      const call: Call = {
        method,
        path: path.replace(/^\/api\/v1/, ""),
        headers: new Headers(init?.headers),
        body:
          typeof init?.body === "string"
            ? (JSON.parse(init.body) as unknown)
            : init?.body instanceof FormData
              ? init.body
              : undefined,
      };
      calls.push(call);
      const handler = routes.get(`${method} ${call.path}`);
      return handler ? handler(call) : apiError(404, "NOT_FOUND", "no such route in the test");
    }),
  );

  return {
    calls,
    on(method: string, path: string, handler: Handler) {
      routes.set(`${method} ${path}`, handler);
    },
    callsTo(method: string, path: string): Call[] {
      return calls.filter((call) => call.method === method && call.path === path);
    },
  };
}

export type FakeServer = ReturnType<typeof fakeServer>;

/** A request that gets no answer at all, as when the line to the internet is cut. */
export function noAnswer(): Promise<Response> {
  return Promise.reject(new TypeError("Failed to fetch"));
}
