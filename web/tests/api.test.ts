import { describe, expect, it, vi } from "vitest";

import {
  ApiError,
  ask,
  deleteDocument,
  detailFrom,
  errorKind,
  errorMessage,
  formatCost,
  normalizeProviders,
  readJson,
  signinInfoFrom,
  uploadDocument,
} from "../lib/api";
import { en } from "../lib/copy";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("errorKind", () => {
  it.each([
    [0, "network"],
    [400, "bad_request"],
    [401, "unauthorized"],
    [403, "forbidden"],
    [404, "not_found"],
    [409, "bad_request"],
    [413, "too_large"],
    [415, "unsupported"],
    [422, "invalid"],
    [429, "budget"],
    [500, "server"],
    [502, "server"],
    [503, "no_model"],
  ] as const)("maps %i to %s", (status, kind) => {
    expect(errorKind(status)).toBe(kind);
  });
});

describe("detailFrom", () => {
  it("reads a string detail", () => {
    expect(detailFrom({ detail: "admin only" })).toBe("admin only");
  });

  it("joins FastAPI validation messages", () => {
    expect(detailFrom({ detail: [{ msg: "field required" }, { msg: "bad level" }, {}] })).toBe(
      "field required; bad level",
    );
  });

  it("returns null for anything else", () => {
    expect(detailFrom(null)).toBeNull();
    expect(detailFrom("text")).toBeNull();
    expect(detailFrom({ detail: "  " })).toBeNull();
    expect(detailFrom({ detail: [] })).toBeNull();
  });
});

describe("readJson", () => {
  it("returns the parsed body on success", async () => {
    await expect(readJson(json({ a: 1 }))).resolves.toEqual({ a: 1 });
  });

  it("returns undefined for 204", async () => {
    await expect(readJson(new Response(null, { status: 204 }))).resolves.toBeUndefined();
  });

  it("throws ApiError with detail and log id", async () => {
    const error = await readJson(
      json({ detail: "monthly budget reached", status: "budget", log_id: 7 }, 429),
    ).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(429);
    expect(apiError.kind).toBe("budget");
    expect(apiError.detail).toBe("monthly budget reached");
    expect(apiError.logId).toBe(7);
  });

  it("copes with a non-JSON error body", async () => {
    const error = (await readJson(new Response("Bad Gateway", { status: 502 })).catch(
      (e: unknown) => e,
    )) as ApiError;
    expect(error.kind).toBe("server");
    expect(error.detail).toBeNull();
    expect(error.body).toBe("Bad Gateway");
  });

  it("copes with an empty error body", async () => {
    const error = (await readJson(new Response(null, { status: 401 })).catch(
      (e: unknown) => e,
    )) as ApiError;
    expect(error.kind).toBe("unauthorized");
    expect(error.detail).toBeNull();
  });

  it("rejects a 200 that is not JSON", async () => {
    await expect(readJson(new Response("<html>", { status: 200 }))).rejects.toBeInstanceOf(ApiError);
  });
});

describe("errorMessage", () => {
  it("uses our wording for budget and no-model errors, with the log id", () => {
    expect(errorMessage(new ApiError(429, "x", 12))).toBe(`${en.errors.budget} (Log #12)`);
    expect(errorMessage(new ApiError(503, "x"))).toBe(en.errors.noModel);
  });

  it("prefers the backend detail for client errors", () => {
    expect(errorMessage(new ApiError(403, "cannot upload a document above your own clearance"))).toBe(
      "cannot upload a document above your own clearance",
    );
    expect(errorMessage(new ApiError(400, "unknown model: foo"))).toBe("unknown model: foo");
    expect(errorMessage(new ApiError(413, null))).toBe(en.errors.tooLarge);
  });

  it("never shows server internals", () => {
    expect(errorMessage(new ApiError(500, "Traceback ..."))).toBe(en.errors.server);
  });

  it("treats unknown errors as network failures", () => {
    expect(errorMessage(new TypeError("Failed to fetch"))).toBe(en.errors.network);
    expect(errorMessage(new ApiError(0, null))).toBe(en.errors.network);
  });
});

describe("browser calls", () => {
  it("ask posts JSON and returns the answer", async () => {
    const answer = { text: "hi", sources: [], model: "local", cost_usd: 0 };
    const fetchImpl = vi.fn(async () => json(answer));
    await expect(ask({ question: "q", model: "" }, fetchImpl)).resolves.toEqual(answer);
    const [path, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/ask");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ question: "q", model: null });
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("ask turns a 503 into a no_model ApiError", async () => {
    const fetchImpl = vi.fn(async () => json({ detail: "no model", log_id: 3 }, 503));
    const error = (await ask({ question: "q" }, fetchImpl).catch((e: unknown) => e)) as ApiError;
    expect(error.kind).toBe("no_model");
    expect(error.logId).toBe(3);
  });

  it("wraps a thrown fetch in a network ApiError", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const error = (await ask({ question: "q" }, fetchImpl).catch((e: unknown) => e)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.kind).toBe("network");
  });

  it("uploadDocument sends multipart form data", async () => {
    const fetchImpl = vi.fn(async () => json({ id: 1, title: "T", filename: "a.txt" }, 201));
    const file = new File(["hello"], "a.txt", { type: "text/plain" });
    await uploadDocument({ file, title: "T", level: "internal" }, fetchImpl);
    const [path, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/documents");
    const body = init.body as FormData;
    expect(body.get("level")).toBe("internal");
    expect(body.get("title")).toBe("T");
    expect((body.get("file") as File).name).toBe("a.txt");
  });

  it("deleteDocument resolves on 204 and throws on 404", async () => {
    await expect(deleteDocument(5, vi.fn(async () => new Response(null, { status: 204 })))).resolves.toBeUndefined();
    const error = (await deleteDocument(
      5,
      vi.fn(async () => json({ detail: "document not found" }, 404)),
    ).catch((e: unknown) => e)) as ApiError;
    expect(error.kind).toBe("not_found");
    expect(errorMessage(error)).toBe("document not found");
  });
});

describe("sign-in info", () => {
  it("normalizes providers given as strings or objects", () => {
    expect(normalizeProviders(["google", { name: "microsoft", label: "Microsoft" }, { label: "x" }, 3])).toEqual([
      { name: "google", label: "Google" },
      { name: "microsoft", label: "Microsoft" },
    ]);
    expect(normalizeProviders(undefined)).toEqual([]);
  });

  it("reads auth_mode and providers from a body or its detail", () => {
    expect(signinInfoFrom({ auth_mode: "dev", providers: [] })).toEqual({ auth_mode: "dev", providers: [] });
    expect(signinInfoFrom({ detail: { auth_mode: "oidc", providers: ["google"] } })).toEqual({
      auth_mode: "oidc",
      providers: [{ name: "google", label: "Google" }],
    });
    expect(signinInfoFrom({ detail: "not signed in" })).toBeNull();
  });
});

describe("formatCost", () => {
  it("formats small and regular amounts", () => {
    expect(formatCost(0)).toBe("$0");
    expect(formatCost(0.000123)).toBe("$0.000123");
    expect(formatCost(1.5)).toBe("$1.5000");
    expect(formatCost(undefined)).toBe("$0");
  });
});
