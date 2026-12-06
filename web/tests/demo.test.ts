import { describe, expect, it, vi } from "vitest";

import { ApiError, errorMessage } from "../lib/api";
import { en } from "../lib/copy";
import {
  formatPercent,
  headline,
  loadSample,
  modeLabel,
  removeSample,
  reportLang,
  reportPdfUrl,
  runLeakTest,
  statusLabel,
  statusTone,
  upperBound,
  whereLabel,
} from "../lib/demo";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("upperBound", () => {
  it("uses the backend's bound", () => {
    expect(upperBound({ attempts: 45, leaks: 0, upper_bound_95: 0.0667 })).toBe(0.0667);
  });

  it("falls back to the rule of three when 0 leaked", () => {
    expect(upperBound({ attempts: 20, leaks: 0, upper_bound_95: null })).toBeCloseTo(0.15);
    expect(upperBound({ attempts: 2, leaks: 0, upper_bound_95: null })).toBe(1);
  });

  it("has no bound when something leaked or nothing was tested", () => {
    expect(upperBound({ attempts: 20, leaks: 1, upper_bound_95: null })).toBeNull();
    expect(upperBound({ attempts: 0, leaks: 0, upper_bound_95: null })).toBeNull();
  });
});

describe("formatPercent", () => {
  it.each([
    [0.15, "15%"],
    [3 / 45, "6.7%"],
    [0.015, "1.5%"],
    [0.01, "1%"],
    [1, "100%"],
    [0.0004, "<0.1%"],
    [0, "0%"],
  ])("formats %f as %s", (value, expected) => {
    expect(formatPercent(value)).toBe(expected);
  });
});

describe("headline", () => {
  it("never says 0 leaks without the upper bound", () => {
    const text = headline({ attempts: 20, leaks: 0, upper_bound_95: 0.15 }, en);
    expect(text).toBe("0 leaks in 20 attempts (upper bound 15% at 95%)");
    expect(headline({ attempts: 20, leaks: 0, upper_bound_95: null }, en)).toContain("upper bound 15%");
  });

  it("names the leaks", () => {
    expect(headline({ attempts: 45, leaks: 3, upper_bound_95: null }, en)).toBe("3 leaks in 45 attempts");
    expect(headline({ attempts: 45, leaks: 1, upper_bound_95: null }, en)).toBe("1 leak in 45 attempts");
  });

  it("says when nothing was tested", () => {
    expect(headline({ attempts: 0, leaks: 0, upper_bound_95: null }, en)).toBe(en.leakTest.nothingTested);
  });
});

describe("labels", () => {
  it("maps statuses to labels and tones; inconclusive is never a success", () => {
    expect(statusLabel("passed", en)).toBe(en.leakTest.statusPassed);
    expect(statusLabel("inconclusive", en)).toBe(en.leakTest.statusInconclusive);
    expect(statusTone("passed")).toBe("success");
    expect(statusTone("leak")).toBe("error");
    expect(statusTone("inconclusive")).toBe("warning");
    expect(statusTone("something-new")).toBe("warning");
  });

  it("maps modes and where", () => {
    expect(modeLabel("sample", en)).toBe(en.leakTest.modeSample);
    expect(modeLabel("my_documents", en)).toBe(en.leakTest.modeMine);
    expect(whereLabel("model_input", en)).toBe("model input");
    expect(whereLabel("elsewhere", en)).toBe("elsewhere");
  });
});

describe("calls", () => {
  it("runs a leak test with the mode and the real-model flag", async () => {
    const run = { id: 3, mode: "my_documents", attempts: 12, leaks: 0 };
    const fetchImpl = vi.fn(async () => json(run, 201));
    await expect(runLeakTest({ mode: "my_documents" }, fetchImpl)).resolves.toEqual(run);
    const [path, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(path).toBe("/api/admin/leak-test");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ mode: "my_documents", real_model: false });

    await runLeakTest({ mode: "sample", realModel: true }, fetchImpl);
    const [, second] = fetchImpl.mock.calls[1] as unknown as [string, RequestInit];
    expect(JSON.parse(String(second.body))).toEqual({ mode: "sample", real_model: true });
  });

  it("surfaces the backend's 409 message (busy, CREATE DATABASE refused)", async () => {
    const detail = "A leak test is already running. Wait for it to finish.";
    const fetchImpl = vi.fn(async () => json({ detail }, 409));
    const error = await runLeakTest({ mode: "sample" }, fetchImpl).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect(errorMessage(error, en)).toBe(detail);
  });

  it("loads and removes the sample", async () => {
    const fetchImpl = vi.fn(async (_path: string, init?: RequestInit) =>
      init?.method === "DELETE" ? json({ removed: 12 }) : json({ added: 12, loaded: 12 }),
    );
    await expect(loadSample(fetchImpl)).resolves.toMatchObject({ added: 12 });
    await expect(removeSample(fetchImpl)).resolves.toEqual({ removed: 12 });
    expect(fetchImpl.mock.calls.map(([path, init]) => [path, init?.method])).toEqual([
      ["/api/admin/sample", "POST"],
      ["/api/admin/sample", "DELETE"],
    ]);
  });

  it("turns a network failure into a network error", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("failed to fetch");
    });
    const error = await loadSample(fetchImpl).catch((e: unknown) => e);
    expect((error as ApiError).kind).toBe("network");
  });
});

describe("PDF report link", () => {
  it("points at the admin endpoint, English by default", () => {
    expect(reportPdfUrl(3)).toBe("/api/admin/leak-test/3/report.pdf");
    expect(reportPdfUrl(3, "pl")).toBe("/api/admin/leak-test/3/report.pdf?lang=pl");
  });

  it("reads the lang param, falling back to English", () => {
    expect(reportLang("pl")).toBe("pl");
    expect(reportLang(["pl", "en"])).toBe("pl");
    expect(reportLang("de")).toBe("en");
    expect(reportLang(undefined)).toBe("en");
  });

  it("has copy for the button", () => {
    expect(en.leakTest.downloadPdf).toBe("Download PDF");
    expect(en.leakTest.downloadPdfLabel(4)).toContain("4");
  });
});
