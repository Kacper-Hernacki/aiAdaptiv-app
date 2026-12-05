import { describe, expect, it } from "vitest";
import { normaliseServerUrl } from "./serverUrl";

const ok = (url: string) => ({ ok: true, url });
const err = (error: string) => ({ ok: false, error });

describe("normaliseServerUrl", () => {
  it.each([
    ["https://ai.company.com", "https://ai.company.com"],
    ["https://ai.company.com/", "https://ai.company.com"],
    ["  https://ai.company.com  ", "https://ai.company.com"],
    ["ai.company.com", "https://ai.company.com"],
    ["AI.Company.COM/", "https://ai.company.com"],
    ["HTTPS://AI.COMPANY.COM", "https://ai.company.com"],
    ["https://ai.company.com:443", "https://ai.company.com"],
    ["https://ai.company.com:8443/", "https://ai.company.com:8443"],
    ["ai.company.com:8443", "https://ai.company.com:8443"],
    ["https://company.com/kb/", "https://company.com/kb"],
    ["https://ai.company.com/?x=1#frag", "https://ai.company.com"],
    ["https://ai.company.com//", "https://ai.company.com"],
  ])("normalises %j", (input, expected) => {
    expect(normaliseServerUrl(input)).toEqual(ok(expected));
  });

  it.each([
    ["http://localhost:8000", "http://localhost:8000"],
    ["http://localhost:8000/", "http://localhost:8000"],
    ["http://127.0.0.1:8000", "http://127.0.0.1:8000"],
    ["localhost:8000", "http://localhost:8000"],
    ["127.0.0.1:8000", "http://127.0.0.1:8000"],
    ["https://localhost:8443", "https://localhost:8443"],
  ])("allows local http %j", (input, expected) => {
    expect(normaliseServerUrl(input)).toEqual(ok(expected));
  });

  it.each([
    ["http://ai.company.com", "insecure"],
    ["http://192.168.1.10:8000", "insecure"],
    ["http://localhost.evil.com", "insecure"],
    ["http://127.0.0.2", "insecure"],
  ])("rejects plain http to %j", (input, error) => {
    expect(normaliseServerUrl(input)).toEqual(err(error));
  });

  it.each([
    ["", "empty"],
    ["   ", "empty"],
    ["ftp://ai.company.com", "scheme"],
    ["file:///etc/passwd", "scheme"],
    ["javascript:alert(1)", "scheme"],
    ["mailto:it@company.com", "scheme"],
    ["https://user:pass@ai.company.com", "credentials"],
    ["https://ai company.com", "invalid"],
    ["https://", "invalid"],
    ["https://[bad", "invalid"],
  ])("rejects %j", (input, error) => {
    expect(normaliseServerUrl(input)).toEqual(err(error));
  });
});
