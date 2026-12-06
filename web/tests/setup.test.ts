import { describe, expect, it, vi } from "vitest";

import { ApiError, errorMessage } from "../lib/api";
import { en } from "../lib/copy";
import {
  WIZARD_STEPS,
  claimSetup,
  domainsFromRows,
  initialStep,
  maskedSecret,
  modelsBody,
  nextStep,
  normalizeDomain,
  parseStep,
  previousStep,
  rowsFromDomains,
  saveModels,
  saveSignIn,
  testKey,
  testSigninHref,
  withheldProvider,
} from "../lib/setup";

const LEVELS = ["public", "internal", "confidential", "restricted"];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** A fetch stand-in answering every call with a fresh copy of `body`. */
function recorder(body: unknown, status = 200) {
  return vi.fn(async (input: string, init?: RequestInit) => {
    void input;
    void init;
    return json(body, status);
  });
}

describe("wizard steps", () => {
  it("goes code → sign-in → domains → model", () => {
    expect(WIZARD_STEPS).toEqual(["code", "signin", "domains", "model"]);
    expect(nextStep("code")).toBe("signin");
    expect(nextStep("model")).toBeNull();
    expect(previousStep("signin")).toBe("code");
    expect(previousStep("code")).toBeNull();
  });

  it("parses ?step= and ignores anything else", () => {
    expect(parseStep("domains")).toBe("domains");
    expect(parseStep(["model", "code"])).toBe("model");
    expect(parseStep("admin")).toBeNull();
    expect(parseStep(undefined)).toBeNull();
  });

  it("starts at the code while setup is pending, whoever asks", () => {
    expect(initialStep(true, false, "model")).toBe("code");
    expect(initialStep(true, true, null)).toBe("code");
  });

  it("after setup lets only an admin continue, never back to the code", () => {
    expect(initialStep(false, false, "domains")).toBeNull();
    expect(initialStep(false, true, "domains")).toBe("domains");
    expect(initialStep(false, true, "code")).toBe("signin");
    expect(initialStep(false, true, null)).toBe("signin");
  });

  it("test sign-in goes to the backend provider login and back to the wizard", () => {
    expect(testSigninHref("google")).toBe("/login/google?next=%2Fsetup%3Fstep%3Ddomains");
    expect(testSigninHref("microsoft", "/settings")).toBe("/login/microsoft?next=%2Fsettings");
  });
});

describe("domains", () => {
  it("normalises like the backend", () => {
    expect(normalizeDomain("  @Acme.COM ")).toBe("acme.com");
  });

  it("builds the PUT body from rows, skipping empty rows", () => {
    const result = domainsFromRows(
      [
        { domain: "Acme.com", level: "internal" },
        { domain: "", level: "public" },
        { domain: "@partner.org", level: "confidential" },
      ],
      LEVELS,
    );
    expect(result).toEqual({ ok: true, domains: { "acme.com": "internal", "partner.org": "confidential" } });
  });

  it("refuses bad domains, unknown levels and duplicates", () => {
    expect(domainsFromRows([{ domain: "not a domain", level: "public" }], LEVELS)).toEqual({
      ok: false,
      error: { kind: "bad", domain: "not a domain" },
    });
    expect(domainsFromRows([{ domain: "acme.com", level: "secret" }], LEVELS).ok).toBe(false);
    expect(
      domainsFromRows(
        [
          { domain: "acme.com", level: "public" },
          { domain: "ACME.com", level: "internal" },
        ],
        LEVELS,
      ),
    ).toEqual({ ok: false, error: { kind: "duplicate", domain: "acme.com" } });
  });

  it("turns stored domains back into rows", () => {
    expect(rowsFromDomains({ "acme.com": "internal" })).toEqual([{ domain: "acme.com", level: "internal" }]);
  });
});

describe("models body", () => {
  it("leaves out a blank key and model (the stored key is kept)", () => {
    expect(modelsBody({ private: true, fast: { provider: "openai", api_key: "  ", model: "" } })).toEqual({
      private: true,
      fast: { provider: "openai" },
    });
  });

  it("trims a pasted key", () => {
    expect(modelsBody({ private: false, fast: { provider: "mistral", api_key: " sk-123456789 " } })).toEqual({
      private: false,
      fast: { provider: "mistral", api_key: "sk-123456789" },
    });
  });

  it("private only", () => {
    expect(modelsBody({ private: true, fast: null })).toEqual({ private: true, fast: null });
  });
});

describe("browser calls", () => {
  it("claims setup with a trimmed code and email", async () => {
    const fetchImpl = recorder({ admin_email: "boss@acme.com", user_id: 1 }, 201);
    await expect(claimSetup({ code: " abc ", adminEmail: " boss@acme.com " }, fetchImpl)).resolves.toEqual({
      admin_email: "boss@acme.com",
      user_id: 1,
    });
    const [path, init] = fetchImpl.mock.calls[0];
    expect(path).toBe("/api/setup");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("same-origin");
    expect(JSON.parse(String(init?.body))).toEqual({ code: "abc", admin_email: "boss@acme.com" });
  });

  it("a wrong code is a 403 ApiError", async () => {
    const fetchImpl = recorder({ detail: "wrong setup code" }, 403);
    await expect(claimSetup({ code: "x", adminEmail: "a@b.co" }, fetchImpl)).rejects.toMatchObject({
      status: 403,
      detail: "wrong setup code",
    });
  });

  it("network failure is ApiError(0)", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("offline");
    });
    await expect(claimSetup({ code: "x", adminEmail: "a@b.co" }, fetchImpl)).rejects.toBeInstanceOf(ApiError);
  });

  it("sign-in: an empty secret is not sent (kept), tenant only for Microsoft", async () => {
    const fetchImpl = recorder({});
    await saveSignIn("google", { clientId: " id ", clientSecret: "", tenant: "ignored" }, fetchImpl);
    expect(fetchImpl.mock.calls[0][0]).toBe("/api/admin/settings/sign-in/google");
    expect(JSON.parse(String(fetchImpl.mock.calls[0][1]?.body))).toEqual({ client_id: "id" });

    await saveSignIn("microsoft", { clientId: "id", clientSecret: "s3cret", tenant: "tid" }, fetchImpl);
    expect(JSON.parse(String(fetchImpl.mock.calls[1][1]?.body))).toEqual({
      client_id: "id",
      client_secret: "s3cret",
      tenant: "tid",
    });
  });

  it("models and test key send the key only when one was typed", async () => {
    const fetchImpl = recorder({ ok: true, detail: "OpenAI answered." });
    await saveModels({ private: false, fast: { provider: "openai", api_key: "" } }, fetchImpl);
    expect(JSON.parse(String(fetchImpl.mock.calls[0][1]?.body))).toEqual({
      private: false,
      fast: { provider: "openai" },
    });
    await expect(testKey({ provider: "openai", apiKey: " sk-abc " }, fetchImpl)).resolves.toEqual({
      ok: true,
      detail: "OpenAI answered.",
    });
    expect(fetchImpl.mock.calls[1][0]).toBe("/api/admin/settings/models/test");
    expect(JSON.parse(String(fetchImpl.mock.calls[1][1]?.body))).toEqual({ provider: "openai", api_key: "sk-abc" });
  });
});

describe("display", () => {
  it("masks a stored secret to its last 4 characters", () => {
    expect(maskedSecret("7Q2x")).toBe("••••7Q2x");
    expect(maskedSecret(null)).toBe("••••");
  });

  it("names the provider a withheld request did not go to", () => {
    expect(withheldProvider({ status: "withheld", withheld: { provider: "OpenAI" } })).toBe("OpenAI");
    expect(withheldProvider({ status: "ok", withheld: null })).toBeNull();
    expect(en.log.didNotGoTo("OpenAI")).toBe("did not go to OpenAI");
  });

  it("shows the backend's refusal for a withheld question", () => {
    const detail =
      "This question touches confidential documents, and no private model is configured, so it was not sent to OpenAI.";
    const error = new ApiError(409, detail, 12, { detail, status: "withheld", log_id: 12 });
    expect(errorMessage(error, en)).toBe(`${detail} (Log #12)`);
  });

  it("has copy for every wizard step", () => {
    expect(en.setup.steps).toHaveLength(WIZARD_STEPS.length);
    expect(en.setup.steps.every((s) => s.length > 0)).toBe(true);
  });
});
