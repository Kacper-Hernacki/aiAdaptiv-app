import { describe, expect, it } from "vitest";

import {
  DEFAULT_PARTNER_URL,
  dismiss,
  DISMISSED,
  isDismissed,
  PARTNER_CTA_DISMISSED_KEY,
  partnerUrl,
  shouldShowPartnerCta,
  type KeyValueStorage,
} from "../lib/partner";

function memoryStorage(initial: Record<string, string> = {}): KeyValueStorage & { data: Record<string, string> } {
  const data = { ...initial };
  return {
    data,
    getItem: (key) => (key in data ? data[key] : null),
    setItem: (key, value) => {
      data[key] = String(value);
    },
  };
}

const throwing: KeyValueStorage = {
  getItem: () => {
    throw new Error("SecurityError");
  },
  setItem: () => {
    throw new Error("QuotaExceededError");
  },
};

describe("shouldShowPartnerCta", () => {
  it("shows to an admin who has not dismissed it", () => {
    expect(shouldShowPartnerCta({ is_admin: true }, false)).toBe(true);
  });

  it("never shows to non-admins or signed-out visitors", () => {
    expect(shouldShowPartnerCta({ is_admin: false }, false)).toBe(false);
    expect(shouldShowPartnerCta(null, false)).toBe(false);
    expect(shouldShowPartnerCta(undefined, false)).toBe(false);
  });

  it("respects dismissal", () => {
    expect(shouldShowPartnerCta({ is_admin: true }, true)).toBe(false);
    expect(shouldShowPartnerCta({ is_admin: false }, true)).toBe(false);
  });
});

describe("dismissal in storage", () => {
  it("is not dismissed by default", () => {
    expect(isDismissed(memoryStorage())).toBe(false);
  });

  it("remembers a dismissal", () => {
    const storage = memoryStorage();
    expect(dismiss(storage)).toBe(true);
    expect(storage.data[PARTNER_CTA_DISMISSED_KEY]).toBe(DISMISSED);
    expect(isDismissed(storage)).toBe(true);
    expect(shouldShowPartnerCta({ is_admin: true }, isDismissed(storage))).toBe(false);
  });

  it("ignores other values under the key", () => {
    expect(isDismissed(memoryStorage({ [PARTNER_CTA_DISMISSED_KEY]: "0" }))).toBe(false);
  });

  it("treats missing or broken storage as not dismissed", () => {
    expect(isDismissed(null)).toBe(false);
    expect(isDismissed(throwing)).toBe(false);
    expect(dismiss(null)).toBe(false);
    expect(dismiss(throwing)).toBe(false);
  });
});

describe("partnerUrl", () => {
  it("defaults to the aiAdaptiv booking page", () => {
    expect(partnerUrl(undefined)).toBe(DEFAULT_PARTNER_URL);
    expect(partnerUrl("")).toBe(DEFAULT_PARTNER_URL);
    expect(partnerUrl("   ")).toBe(DEFAULT_PARTNER_URL);
  });

  it("uses an http(s) override", () => {
    expect(partnerUrl("https://example.com/book")).toBe("https://example.com/book");
  });

  it("rejects non-http URLs", () => {
    expect(partnerUrl("javascript:alert(1)")).toBe(DEFAULT_PARTNER_URL);
    expect(partnerUrl("not a url")).toBe(DEFAULT_PARTNER_URL);
  });
});
