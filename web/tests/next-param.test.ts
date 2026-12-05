import { describe, expect, it } from "vitest";

import { DEFAULT_NEXT, providerLoginHref, safeNext, signinPath } from "../lib/next-param";

describe("safeNext", () => {
  it.each([
    ["/", "/"],
    ["/documents", "/documents"],
    ["/documents/12", "/documents/12"],
    ["/log?limit=10", "/log?limit=10"],
    ["/documents#top", "/documents#top"],
    ["/%0a", "/%0a"],
    ["/" + "x".repeat(1999), "/" + "x".repeat(1999)],
  ])("keeps same-origin path %s", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });

  it.each([
    undefined,
    null,
    42,
    "",
    "documents",
    "https://evil.example",
    "http://evil.example/path",
    "//evil.example",
    "//evil.example/path",
    "/\\evil.example",
    "/\t/evil.example",
    "/\n/evil.example",
    "javascript:alert(1)",
    "/a b",
    "/caf\u00e9",
    "/" + "x".repeat(2000),
  ])("rejects %j", (input) => {
    expect(safeNext(input)).toBe(DEFAULT_NEXT);
  });

  it("does not loop back to the sign-in page", () => {
    expect(safeNext("/signin")).toBe("/");
    expect(safeNext("/signin?next=/log")).toBe("/");
  });

  it("takes the first value of a repeated parameter", () => {
    expect(safeNext(["/log", "/documents"])).toBe("/log");
    expect(safeNext(["https://evil.example", "/log"])).toBe("/");
  });

  it("normalizes dot segments without leaving the origin", () => {
    expect(safeNext("/a/../documents")).toBe("/documents");
    expect(safeNext("/../../etc")).toBe("/etc");
  });
});

describe("signinPath", () => {
  it("omits next for the default target", () => {
    expect(signinPath()).toBe("/signin");
    expect(signinPath("/")).toBe("/signin");
    expect(signinPath("https://evil.example")).toBe("/signin");
  });

  it("encodes the target", () => {
    expect(signinPath("/documents/3")).toBe("/signin?next=%2Fdocuments%2F3");
    expect(signinPath("/log?limit=5")).toBe("/signin?next=%2Flog%3Flimit%3D5");
  });
});

describe("providerLoginHref", () => {
  it("adds a safe next to the backend login_url", () => {
    expect(providerLoginHref("/login/google", "/documents")).toBe("/login/google?next=%2Fdocuments");
    expect(providerLoginHref("/login/microsoft", "//evil.example")).toBe("/login/microsoft?next=%2F");
    expect(providerLoginHref("/login/x?tenant=a", "/log")).toBe("/login/x?tenant=a&next=%2Flog");
  });

  it("refuses login URLs that leave the origin", () => {
    expect(providerLoginHref("https://evil.example/login", "/")).toBeNull();
    expect(providerLoginHref("//evil.example/login", "/")).toBeNull();
    expect(providerLoginHref("/\\evil.example", "/")).toBeNull();
  });
});
