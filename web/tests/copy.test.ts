import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { copyFor, en, isLocale, LOCALES, pl, plPlural } from "../lib/copy";
import { headline, reportPdfUrl } from "../lib/demo";
import { localeFromAcceptLanguage, parseAcceptLanguage, resolveLocale } from "../lib/locale";

type Entry = { path: string; value: unknown };

/** Every leaf of a copy object (arrays and objects are walked), with its dotted path. */
function leaves(value: unknown, path = ""): Entry[] {
  if (Array.isArray(value)) return value.flatMap((item, i) => leaves(item, `${path}[${i}]`));
  if (value !== null && typeof value === "object") {
    return Object.entries(value).flatMap(([key, item]) => leaves(item, path ? `${path}.${key}` : key));
  }
  return [{ path, value }];
}

/** The shape of a copy object: object keys, array lengths and leaf kinds. */
function shape(value: unknown): unknown {
  if (Array.isArray(value)) return { array: value.length };
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(
      Object.keys(value)
        .sort()
        .map((key) => [key, shape((value as Record<string, unknown>)[key])]),
    );
  }
  return typeof value;
}

/** Sample arguments for a copy function, by its declared arity: numbers and strings both work. */
const sampleArgs: unknown[][] = [[1], [2], [5], [12], [22], [0], ["internal"], ["Acme"], ["a.example"]];

describe("copy", () => {
  it("has the same keys, array lengths and leaf kinds in pl and en", () => {
    expect(shape(pl)).toEqual(shape(en));
    expect(leaves(pl).map((e) => e.path)).toEqual(leaves(en).map((e) => e.path));
  });

  it.each([
    ["en", en],
    ["pl", pl],
  ] as const)("has no empty strings in %s", (_, copy) => {
    const empty = leaves(copy).filter((e) => typeof e.value === "string" && e.value.trim() === "");
    expect(empty.map((e) => e.path)).toEqual([]);
  });

  it.each([
    ["en", en],
    ["pl", pl],
  ] as const)("has functions in %s that return non-empty text for sample arguments", (_, copy) => {
    const functions = leaves(copy).filter((e) => typeof e.value === "function");
    expect(functions.length).toBeGreaterThan(20);
    for (const { path, value } of functions) {
      const fn = value as (...args: unknown[]) => unknown;
      for (const args of sampleArgs) {
        const filled = Array.from({ length: Math.max(fn.length, 1) }, (_, i) => args[i % args.length]);
        const text = fn(...filled);
        expect(typeof text, path).toBe("string");
        expect((text as string).trim(), path).not.toBe("");
      }
    }
  });

  it("has a function in pl wherever en has one", () => {
    const kinds = (copy: unknown) => leaves(copy).map((e) => [e.path, typeof e.value === "function"]);
    expect(kinds(pl)).toEqual(kinds(en));
  });

  it("looks copy up by locale, English for anything unknown", () => {
    expect(copyFor("pl")).toBe(pl);
    expect(copyFor("en")).toBe(en);
    expect(copyFor("de")).toBe(en);
    expect(copyFor(undefined)).toBe(en);
    expect(LOCALES).toEqual(["en", "pl"]);
    expect(isLocale("pl")).toBe(true);
    expect(isLocale("PL")).toBe(false);
  });
});

describe("Polish plural forms", () => {
  const form = (n: number) => plPlural(n, "one", "few", "many");

  it("uses one for 1, few for 2-4 and many for 5+", () => {
    expect([1, 2, 3, 4, 5, 11].map(form)).toEqual(["one", "few", "few", "few", "many", "many"]);
  });

  it("uses many for 12-14 and for 0, few again for 22-24", () => {
    expect([0, 12, 13, 14, 21, 22, 24, 25, 102, 112, 122].map(form)).toEqual([
      "many",
      "many",
      "many",
      "many",
      "many",
      "few",
      "few",
      "many",
      "few",
      "many",
      "few",
    ]);
  });

  it("words counts in the Polish copy", () => {
    expect(pl.leakTest.leaksFound(1, 1)).toBe("1 przeciek w 1 próbie");
    expect(pl.leakTest.leaksFound(2, 5)).toBe("2 przecieki w 5 próbach");
    expect(pl.leakTest.leaksFound(5, 22)).toBe("5 przecieków w 22 próbach");
    expect(pl.leakTest.leaksFound(12, 40)).toBe("12 przecieków w 40 próbach");
    expect(pl.leakTest.leaksFound(22, 40)).toBe("22 przecieki w 40 próbach");
    expect(pl.ask.redacted(1)).toBe("1 element przed wysłaniem");
    expect(pl.ask.redacted(2)).toBe("2 elementy przed wysłaniem");
    expect(pl.ask.redacted(5)).toBe("5 elementów przed wysłaniem");
    expect(pl.ask.redacted(12)).toBe("12 elementów przed wysłaniem");
    expect(pl.ask.redacted(22)).toBe("22 elementy przed wysłaniem");
    expect(pl.sample.removed(1)).toBe("Usunięto 1 dokument przykładowy.");
    expect(pl.sample.removed(3)).toBe("Usunięto 3 dokumenty przykładowe.");
    expect(pl.sample.removed(13)).toBe("Usunięto 13 dokumentów przykładowych.");
  });

  it("writes the leak-test headline in Polish with a decimal comma", () => {
    expect(headline({ attempts: 45, leaks: 0, upper_bound_95: 0.0667 }, pl)).toBe(
      "0 przecieków w 45 próbach (górna granica 6,7% przy ufności 95%)",
    );
    expect(headline({ attempts: 0, leaks: 0, upper_bound_95: null }, pl)).toBe(pl.leakTest.nothingTested);
    expect(pl.leakTest.duration(1500)).toBe("1,5 s");
  });
});

describe("locale resolution", () => {
  it("lets the cookie win over Accept-Language", () => {
    expect(resolveLocale({ cookie: "pl", acceptLanguage: "en-US,en;q=0.9" })).toBe("pl");
    expect(resolveLocale({ cookie: "en", acceptLanguage: "pl-PL,pl;q=0.9" })).toBe("en");
  });

  it("ignores an unknown cookie and falls back to Accept-Language", () => {
    expect(resolveLocale({ cookie: "de", acceptLanguage: "pl" })).toBe("pl");
    expect(resolveLocale({ cookie: "", acceptLanguage: "pl" })).toBe("pl");
  });

  it("uses Accept-Language with q-values", () => {
    expect(resolveLocale({ acceptLanguage: "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7" })).toBe("pl");
    expect(resolveLocale({ acceptLanguage: "en;q=0.5, pl;q=0.8" })).toBe("pl");
    expect(resolveLocale({ acceptLanguage: "de-DE, en;q=0.4, pl;q=0.3" })).toBe("en");
    expect(resolveLocale({ acceptLanguage: "de, PL-pl;q=0.2" })).toBe("pl");
  });

  it("skips languages with q=0 and the wildcard", () => {
    expect(resolveLocale({ acceptLanguage: "pl;q=0, en;q=0.1" })).toBe("en");
    expect(localeFromAcceptLanguage("*, pl;q=0")).toBeNull();
  });

  it("defaults to English for unknown or missing input", () => {
    expect(resolveLocale({})).toBe("en");
    expect(resolveLocale({ cookie: null, acceptLanguage: null })).toBe("en");
    expect(resolveLocale({ cookie: "fr", acceptLanguage: "de-DE,fr;q=0.9" })).toBe("en");
    expect(resolveLocale({ acceptLanguage: "garbage;;;" })).toBe("en");
  });

  it("orders Accept-Language tags by q, keeping header order on ties", () => {
    expect(parseAcceptLanguage("en;q=0.5, de, pl;q=0.5, fr;q=0.9")).toEqual(["de", "fr", "en", "pl"]);
    expect(parseAcceptLanguage("")).toEqual([]);
  });

  it("asks for the Polish PDF report when the UI is Polish", () => {
    expect(reportPdfUrl(7, resolveLocale({ cookie: "pl" }))).toBe("/api/admin/leak-test/7/report.pdf?lang=pl");
    expect(reportPdfUrl(7, resolveLocale({ cookie: "en" }))).toBe("/api/admin/leak-test/7/report.pdf");
  });
});

// ---------------------------------------------------------------------------
// No hardcoded user-facing strings in app/ and components/

const root = fileURLToPath(new URL("..", import.meta.url));

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.tsx?$/.test(name) ? [path] : [];
  });
}

/**
 * JSX text between tags (`>Some words<`) and user-facing attributes given a
 * literal (`aria-label="..."`, `placeholder="..."`, `title="..."`, `alt="..."`).
 * Brand-neutral symbols (`–`, `·`, `←`, `#`, `[`, `(`) are allowed.
 */
function hardcodedStrings(source: string): string[] {
  const found: string[] = [];
  const text = /(?<![=>])>\s*([A-Za-zÀ-ž][^<>{}\n]*?)\s*</g;
  const attr = /\b(aria-label|placeholder|title|alt)="([^"]*)"/g;
  for (const match of source.matchAll(text)) found.push(match[1].trim());
  for (const match of source.matchAll(attr)) {
    // A literal value that is a technical constant (e.g. Microsoft's "common" tenant) is allowed.
    if (/[A-Za-z]{2,}/.test(match[2]) && match[2] !== "common") found.push(`${match[1]}="${match[2]}"`);
  }
  return found;
}

describe("user-facing strings", () => {
  it("are detected by the check", () => {
    expect(
      hardcodedStrings('<p className="x">Hello world</p>\n<input placeholder="Type here" />\n<span>{t.ok}</span>'),
    ).toEqual(["Hello world", 'placeholder="Type here"']);
    expect(hardcodedStrings("const a: Promise<Copy> = load();\n{x ? (\n<p>{t.a}</p>\n) : y ? (")).toEqual([]);
  });

  it("come from copy in app/ and components/", () => {
    const offenders = ["app", "components"]
      .flatMap((dir) => sourceFiles(join(root, dir)))
      .flatMap((file) =>
        hardcodedStrings(readFileSync(file, "utf8")).map((text) => `${relative(root, file)}: ${text}`),
      );
    expect(offenders).toEqual([]);
  });
});
