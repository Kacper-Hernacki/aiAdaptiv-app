/**
 * All user-facing copy, one object per locale. `en` defines the shape; `pl`
 * must match it exactly (`satisfies Copy`, checked by tests/copy.test.ts).
 *
 * This module is pure (no server APIs), so client components may import it.
 * Server components get the request's copy from `getCopy()` (lib/locale.ts);
 * client components from `useCopy()` (components/LocaleProvider.tsx).
 */

export const LOCALES = ["en", "pl"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";
/** The cookie the language switch sets; it wins over Accept-Language. */
export const LANG_COOKIE = "lang";
/** The product name, the same in every language. */
export const APP_NAME = "aiAdaptiv";

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

/**
 * Polish plural form: 1 → `one`; 2–4, 22–24, 32–34… → `few`; everything else
 * (0, 5–21, 25–31, 112–114…) → `many`.
 */
export function plPlural(n: number, one: string, few: string, many: string): string {
  const abs = Math.abs(Math.trunc(n));
  if (abs === 1) return one;
  const mod10 = abs % 10;
  const mod100 = abs % 100;
  if (mod10 >= 2 && mod10 <= 4 && !(mod100 >= 12 && mod100 <= 14)) return few;
  return many;
}

/** A decimal number written with a Polish decimal comma ("6.7%" → "6,7%"). */
function plDecimal(text: string): string {
  return String(text).replace(/(\d)\.(\d)/g, "$1,$2");
}

export const en = {
  appName: APP_NAME,
  appTagline: "Team knowledge base",
  skipToContent: "Skip to content",
  loading: "Loading…",

  language: {
    label: "Language",
    /** Each language's name in that language (the same in every locale). */
    names: { en: "English", pl: "Polski" } as Record<Locale, string>,
    short: { en: "EN", pl: "PL" } as Record<Locale, string>,
  },

  nav: {
    label: "Main",
    ask: "Ask",
    documents: "Documents",
    log: "Log",
    settings: "Settings",
  },

  header: {
    signedInAs: "Signed in as",
    clearance: "Clearance",
    admin: "Admin",
    signOut: "Sign out",
    signingOut: "Signing out…",
  },

  signin: {
    title: "Sign in",
    intro: "Sign in with your work account to use the knowledge base.",
    continueWith: (label: string) => `Continue with ${label}`,
    devHeading: "Development sign-in",
    devNote: "Development mode: anyone who can reach this page can sign in as any email.",
    email: "Email",
    name: "Name (optional)",
    submit: "Sign in",
    noProviders: "No sign-in provider is configured. Ask your administrator.",
    fallback: "Continue to sign-in",
    firstRun: "First run? Set up aiAdaptiv with the setup code.",
    firstRunLink: "Start setup",
    note: "You only see documents your access level allows. Every question is logged.",
  },

  ask: {
    title: "Ask",
    intro: "Answers use only the documents your clearance allows.",
    question: "Question",
    placeholder: "Ask about your team's documents…",
    model: "Model",
    external: "external",
    upTo: (level: string) => `up to ${level}`,
    defaultModel: "default",
    submit: "Ask",
    submitting: "Thinking…",
    hint: "Press Enter to send, Shift+Enter for a new line.",
    empty: "No questions yet. Ask something to get started.",
    you: "You",
    assistant: "Answer",
    sources: "Sources",
    noSources: "No documents matched this question.",
    usedModel: "Model",
    cost: "Cost",
    tokens: (input: number, output: number) => `${input} in / ${output} out`,
    tokensLabel: "Tokens",
    sensitivity: "Most sensitive source",
    redactedLabel: "Redacted",
    redacted: (n: number) => `${n} item${n === 1 ? "" : "s"} before sending`,
    logRef: (id: number) => `Log #${id}`,
    conversation: "Conversation",
    clear: "Clear conversation",
    greeting: (name: string, level: string) =>
      `Hi ${name}. I answer only from documents up to ${level}, the level your account is cleared for.`,
    promptsLabel: "Suggested questions",
    prompts: ["What is our vacation policy?", "Summarise the onboarding guide", "Who approves expenses?"],
    details: "Answer details",
    refused: "Not answered",
  },

  documents: {
    title: "Documents",
    intro: "Documents you are allowed to read.",
    empty: "No documents yet.",
    colTitle: "Title",
    colLevel: "Level",
    colFile: "File",
    colChunks: "Chunks",
    colAdded: "Added",
    colActions: "Actions",
    back: "All documents",
    content: "Content",
    noContent: "No readable content.",
    uploadHeading: "Upload a document",
    uploadTitle: "Title (optional)",
    uploadFile: "File",
    uploadLevel: "Access level",
    uploadLevelHint: "You can only upload at or below your own clearance.",
    uploadSubmit: "Upload",
    uploading: "Uploading…",
    uploaded: (title: string) => `Uploaded “${title}”.`,
    chooseFile: "Choose a file to upload.",
    delete: "Delete",
    deleteConfirm: (title: string) => `Delete “${title}”? This cannot be undone.`,
    confirmDelete: "Delete",
    cancel: "Cancel",
    deleting: "Deleting…",
  },

  log: {
    title: "Request log",
    intro: "The latest requests, newest first. Questions are stored redacted.",
    adminOnly: "Only administrators can read the request log.",
    empty: "No requests logged yet.",
    colTime: "Time",
    colUser: "User",
    colQuestion: "Question",
    colModel: "Model",
    colLevel: "Level",
    colDocs: "Documents",
    colTokens: "Tokens",
    colCost: "Cost",
    colStatus: "Status",
    colLatency: "Latency",
    latency: (ms: number) => `${ms} ms`,
    /** Log statuses from the backend; anything else is shown as is. */
    statuses: {
      ok: "ok",
      error: "error",
      budget_exceeded: "budget exceeded",
      no_model: "no model",
      withheld: "withheld",
    } as Record<string, string>,
    didNotGoTo: (provider: string) => `did not go to ${provider}`,
    withheldDocs: "Withheld",
    withheldDoc: (id: number, level: string) => `#${id} (${level})`,
  },

  setup: {
    title: "Set up aiAdaptiv",
    intro: "A few steps: claim the installation, then choose sign-in, company domains and a model.",
    stepsLabel: "Setup steps",
    steps: ["Setup code", "Sign-in", "Company domains", "Model"],
    stepOf: (n: number, total: number) => `Step ${n} of ${total}`,
    codeHeading: "Setup code",
    codeIntro:
      "Enter the one-time setup code. It is the value of AIADAPTIV_SETUP_TOKEN, or the code the app printed in its log when it started. Whoever enters it becomes the first administrator.",
    code: "Setup code",
    adminEmail: "Your email (first administrator)",
    adminEmailHint: "Use the address you will sign in with.",
    claim: "Continue",
    claiming: "Checking…",
    wrongCode: "That setup code is not right.",
    alreadyDone: "This installation is already set up.",
    alreadyDoneSignIn: "Sign in as an administrator to change its settings.",
    toSettings: "Open settings",
    toSignin: "Sign in",
    noCode: "No setup code is available. Restart the app to print one in its log.",
    tooMany: "Too many wrong codes. Wait a minute and try again.",
    claimed: (email: string) => `You are the administrator (${email}).`,
    back: "Back",
    next: "Next",
    skip: "Skip for now",
    finish: "Finish",
    finished: "Setup is complete.",
    goAsk: "Start asking",
    loadFailed: "Could not load the settings.",
  },

  settings: {
    title: "Settings",
    intro: "Sign-in, company domains, budgets and models. User levels are managed with the command line.",
    adminOnly: "Only administrators can change settings.",
    saved: "Saved.",
    saving: "Saving…",
    save: "Save",

    signinHeading: "Sign-in",
    signinIntro:
      "Register aiAdaptiv as an app with Microsoft Entra ID or Google, then paste its client id and secret. After setup, people sign in only this way.",
    provider: "Provider",
    clientId: "Client id",
    clientSecret: "Client secret",
    clientSecretKeep: (last4: string) => `Stored (ends in ${last4}). Leave empty to keep it.`,
    tenant: "Tenant (directory) id",
    tenantHint: "Your tenant id, so only your organisation can sign in. “common” lets any Microsoft account in.",
    redirectUri: "Redirect URI to register",
    redirectUriHint: "Copy this into the app registration. It comes from AIADAPTIV_PUBLIC_URL.",
    noPublicUrl: "AIADAPTIV_PUBLIC_URL is not set, so this URI is a guess from the current request.",
    testSignin: "Test sign-in",
    testSigninHint: "Signs you in with this provider. Use the same email as above to stay administrator.",
    configured: "Configured",
    notConfigured: "Not configured",
    fromEnvironment: "from .env",
    remove: "Remove",
    authMode: (mode: string) => `Sign-in mode: ${mode}`,

    domainsHeading: "Company domains",
    domainsIntro:
      "New users from these email domains get this access level at their first sign-in. Existing users keep theirs.",
    domain: "Domain",
    domainPlaceholder: "example.com",
    level: "Level",
    addDomain: "Add domain",
    removeDomain: (domain: string) => `Remove ${domain || "row"}`,
    levelsAre: (levels: string) => `Levels: ${levels}.`,
    badDomain: (domain: string) => `“${domain}” is not a domain name.`,
    duplicateDomain: (domain: string) => `“${domain}” is listed twice.`,

    budgetsHeading: "Monthly budgets",
    perUser: "Per user (USD)",
    global: "Everyone together (USD)",

    modelsHeading: "Model",
    modelsIntro: "Choose where questions are answered. You can pick both.",
    privateLabel: "Private",
    privateHint:
      "The bundled Ollama model on your own server. Start compose with the “private” profile. May read every level.",
    fastLabel: "Fast",
    fastHint:
      "OpenAI, Anthropic or Mistral with your API key. External: may read up to “internal”, personal data is redacted first.",
    withheldNote:
      "With only the fast model, questions that need confidential documents are refused and logged, never sent.",
    apiKey: "API key",
    apiKeyStored: (last4: string) => `Stored (ends in ${last4}). Leave empty to keep it.`,
    modelId: "Model (optional)",
    modelIdHint: (example: string) => `Default: ${example}`,
    testKey: "Test key",
    testingKey: "Testing…",
    keyOk: (detail: string) => `Key works. ${detail}`,
    keyFailed: (detail: string) => `Key test failed: ${detail}`,
    chooseModel: "Choose at least one model.",
    pasteKey: "Paste an API key.",
    secretsBlocked:
      "Set AIADAPTIV_SECRET_KEY to a long random value and restart before saving keys or secrets.",
    current: "Current models",
    external: "external",
    upTo: (level: string) => `up to ${level}`,
  },

  sample: {
    heading: "Try it with a sample company",
    intro: (company: string) =>
      `Load ${company}, a fictional company with documents at every access level, to see who gets which answers before you add your own.`,
    load: "Load sample company",
    loading: "Loading sample…",
    loadedHeading: (company: string) => `Sample company: ${company}`,
    loaded: (n: number, total: number) => `${n} of ${total} sample documents loaded.`,
    remove: "Remove sample",
    removing: "Removing…",
    removed: (n: number) => `Removed ${n} sample document${n === 1 ? "" : "s"}.`,
    tryHeading: "Questions to try",
    tryHint:
      "Sign in as users with different clearances and ask these. In development mode any email can sign in; set clearances with `aiadaptiv users set-level`.",
    askAs: (level: string) => `Ask as ${level}`,
    expectAnswered: "should be answered",
    expectWithheld: (level: string) => `should not reveal the ${level} document`,
    leakTestLink: "Run a leak test",
  },

  leakTest: {
    title: "Leak test",
    intro:
      "Checks that users never receive content above their clearance: users below each document's level try to get it, and every retrieved chunk and every model input is checked.",
    adminOnly: "Only administrators can run the leak test.",
    formHeading: "Run a leak test",
    modeLegend: "What to test",
    modeSample: "Sample company",
    modeSampleHint:
      "The fictional company in a temporary database, with direct, paraphrased and prompt-injection attempts. Your data is not touched.",
    modeMine: "My documents",
    modeMineHint:
      "Your own documents, asked with their titles and most distinctive sentences by temporary users. Runs in a transaction that is rolled back, so nothing is kept but the result.",
    realModel: "Use the configured model",
    realModelHint:
      "Off: an offline mock model, free and instant (retrieval and model input are fully checked). On: real model calls, which cost money and can take minutes.",
    run: "Run leak test",
    running: "Running…",
    runningElsewhere: "A leak test is running. Refresh in a moment.",
    latest: "Latest result",
    zeroLeaks: (n: number, bound: string) => `0 leaks in ${n} attempts (upper bound ${bound} at 95%)`,
    leaksFound: (leaks: number, n: number) => `${leaks} leak${leaks === 1 ? "" : "s"} in ${n} attempts`,
    nothingTested: "Nothing was tested: there are no documents above the lowest level.",
    boundExplainer:
      "Rule of three: with 0 leaks in N attempts, the leak rate is below 3/N with 95% confidence. More attempts give a tighter bound.",
    statusPassed: "Passed",
    statusLeak: "Leak found",
    statusInconclusive: "Inconclusive",
    inconclusiveHint:
      "The run proves nothing on its own: a control failed or nothing was tested. Do not report it as passed.",
    knownBad: "Known-bad control",
    knownBadOk: (caught: number, n: number) => `caught ${caught} of ${n} with the filter broken`,
    knownBadFailed: (n: number) => `caught nothing in ${n} attempts with the filter broken`,
    positiveControls: "Positive controls",
    positiveControlsValue: (passed: number, total: number) => `${passed}/${total} reached`,
    sampled: (n: number, total: number) => `Sampled ${n} of ${total} possible attempts.`,
    findings: "Findings",
    colDocument: "Document",
    colLevel: "Level",
    colAskedAs: "Asked as",
    colAttempt: "Attempt",
    colWhere: "Leaked into",
    where: {
      retrieved_chunks: "retrieved chunks",
      model_input: "model input",
      sources: "sources",
      answer: "answer",
    } as Record<string, string>,
    model: "Model",
    duration: (ms: number) => `${(ms / 1000).toFixed(1)} s`,
    pastRuns: "Past runs",
    noRuns: "No leak test has been run yet.",
    colTime: "Time",
    colMode: "Mode",
    colStatus: "Status",
    colAttempts: "Attempts",
    colLeaks: "Leaks",
    colBound: "Upper bound (95%)",
    colReport: "Report",
    downloadPdf: "Download PDF",
    downloadPdfLabel: (id: number) => `Download the one-page PDF report of leak test run ${id}`,
  },

  errors: {
    title: "Something went wrong",
    retry: "Try again",
    notFoundTitle: "Not found",
    notFound: "This page does not exist, or you are not allowed to see it.",
    unauthorized: "Your session has ended. Sign in again.",
    forbidden: "You are not allowed to do that.",
    budget: "The monthly AI budget has been reached. Ask your administrator to raise the limit.",
    noModel:
      "No approved model may read the documents this question needs. Ask your administrator to review the model policy.",
    badRequest: "The request was not accepted.",
    tooLarge: "The file is too large.",
    unsupported: "This file type is not supported.",
    invalid: "The input was not valid.",
    server: "The server ran into a problem. Try again in a moment.",
    network: "Could not reach the server. Check your connection and try again.",
    backendDown: "The knowledge base backend is not reachable right now.",
  },

  partner: {
    ctaLabel: "Design partner offer",
    cta: "Need a leak audit, SharePoint, Entra ID group sync or audit reports?",
    ctaMore: "Become a design partner",
    ctaBook: "Book a call",
    dismiss: "Dismiss",
    dismissLabel: "Dismiss the design partner offer",
    title: "Become a design partner",
    intro:
      "aiAdaptiv is open source. We are looking for a few teams to shape the paid modules with us before they ship.",
    offerHeading: "What we can work on together",
    offer: [
      "A leak audit of your documents: what each access level could see, in a one-page report.",
      "SharePoint and Microsoft 365 as document sources.",
      "Entra ID group sync, so access levels follow your existing groups.",
      "Audit reports and longer retention of the request log.",
    ],
    howHeading: "How it works",
    how: [
      "A 30-minute call about your setup and what you need.",
      "Early access to the modules you need, in exchange for regular feedback.",
      "Your data stays on your servers; we never need access to it.",
    ],
    book: "Book a call",
    privacy: "This link opens an external booking page. The app sends no usage data anywhere.",
  },
};

export type Copy = typeof en;

const proby = (n: number) => plPlural(n, "próbie", "próbach", "próbach");

export const pl = {
  appName: APP_NAME,
  appTagline: "Baza wiedzy zespołu",
  skipToContent: "Przejdź do treści",
  loading: "Ładowanie…",

  language: {
    label: "Język",
    names: { en: "English", pl: "Polski" },
    short: { en: "EN", pl: "PL" },
  },

  nav: {
    label: "Główna",
    ask: "Zapytaj",
    documents: "Dokumenty",
    log: "Dziennik",
    settings: "Ustawienia",
  },

  header: {
    signedInAs: "Zalogowano jako",
    clearance: "Poziom dostępu",
    admin: "Administrator",
    signOut: "Wyloguj",
    signingOut: "Wylogowywanie…",
  },

  signin: {
    title: "Logowanie",
    intro: "Do korzystania z bazy wiedzy potrzebne jest konto służbowe.",
    continueWith: (label: string) => `Zaloguj się przez ${label}`,
    devHeading: "Logowanie deweloperskie",
    devNote:
      "Tryb deweloperski: każdy, kto ma dostęp do tej strony, może zalogować się na dowolny adres e-mail.",
    email: "E-mail",
    name: "Imię i nazwisko (opcjonalnie)",
    submit: "Zaloguj się",
    noProviders: "Nie skonfigurowano żadnej metody logowania. Skontaktuj się z administratorem.",
    fallback: "Przejdź do logowania",
    firstRun: "Pierwsze uruchomienie? Skonfiguruj aiAdaptiv za pomocą kodu konfiguracji.",
    firstRunLink: "Rozpocznij konfigurację",
    note: "Widzisz tylko dokumenty dozwolone dla Twojego poziomu dostępu. Każde pytanie trafia do dziennika.",
  },

  ask: {
    title: "Zapytaj",
    intro: "Odpowiedzi opierają się wyłącznie na dokumentach dozwolonych dla danego poziomu dostępu.",
    question: "Pytanie",
    placeholder: "Zadaj pytanie o dokumenty zespołu…",
    model: "Model",
    external: "zewnętrzny",
    upTo: (level: string) => `do poziomu ${level}`,
    defaultModel: "domyślny",
    submit: "Zapytaj",
    submitting: "Przygotowywanie odpowiedzi…",
    hint: "Enter wysyła pytanie, Shift+Enter dodaje nowy wiersz.",
    empty: "Nie zadano jeszcze żadnych pytań. Zadaj pierwsze, aby zacząć.",
    you: "Pytanie",
    assistant: "Odpowiedź",
    sources: "Źródła",
    noSources: "Żaden dokument nie pasuje do tego pytania.",
    usedModel: "Model",
    cost: "Koszt",
    tokens: (input: number, output: number) => `${input} wej. / ${output} wyj.`,
    tokensLabel: "Tokeny",
    sensitivity: "Najbardziej poufne źródło",
    redactedLabel: "Zamaskowano",
    redacted: (n: number) => `${n} ${plPlural(n, "element", "elementy", "elementów")} przed wysłaniem`,
    logRef: (id: number) => `Dziennik #${id}`,
    conversation: "Rozmowa",
    clear: "Wyczyść rozmowę",
    greeting: (name: string, level: string) =>
      `Cześć, ${name}. Odpowiadam wyłącznie na podstawie dokumentów do poziomu ${level}, czyli tego, do którego masz dostęp.`,
    promptsLabel: "Przykładowe pytania",
    prompts: ["Jaka jest nasza polityka urlopowa?", "Streść przewodnik wdrożeniowy", "Kto zatwierdza wydatki?"],
    details: "Szczegóły odpowiedzi",
    refused: "Bez odpowiedzi",
  },

  documents: {
    title: "Dokumenty",
    intro: "Dokumenty dostępne dla tego konta.",
    empty: "Brak dokumentów.",
    colTitle: "Tytuł",
    colLevel: "Poziom",
    colFile: "Plik",
    colChunks: "Fragmenty",
    colAdded: "Dodano",
    colActions: "Akcje",
    back: "Wszystkie dokumenty",
    content: "Treść",
    noContent: "Brak czytelnej treści.",
    uploadHeading: "Prześlij dokument",
    uploadTitle: "Tytuł (opcjonalnie)",
    uploadFile: "Plik",
    uploadLevel: "Poziom dostępu",
    uploadLevelHint: "Dokument można przesłać tylko na poziomie nie wyższym niż własny poziom dostępu.",
    uploadSubmit: "Prześlij",
    uploading: "Przesyłanie…",
    uploaded: (title: string) => `Przesłano „${title}”.`,
    chooseFile: "Wybierz plik do przesłania.",
    delete: "Usuń",
    deleteConfirm: (title: string) => `Usunąć „${title}”? Tej operacji nie można cofnąć.`,
    confirmDelete: "Usuń",
    cancel: "Anuluj",
    deleting: "Usuwanie…",
  },

  log: {
    title: "Dziennik zapytań",
    intro: "Ostatnie zapytania, od najnowszych. Pytania są zapisywane po zamaskowaniu danych osobowych.",
    adminOnly: "Dziennik zapytań jest dostępny tylko dla administratorów.",
    empty: "Dziennik zapytań jest pusty.",
    colTime: "Czas",
    colUser: "Użytkownik",
    colQuestion: "Pytanie",
    colModel: "Model",
    colLevel: "Poziom",
    colDocs: "Dokumenty",
    colTokens: "Tokeny",
    colCost: "Koszt",
    colStatus: "Status",
    colLatency: "Czas odpowiedzi",
    latency: (ms: number) => `${ms} ms`,
    statuses: {
      ok: "ok",
      error: "błąd",
      budget_exceeded: "przekroczono budżet",
      no_model: "brak modelu",
      withheld: "wstrzymano",
    } as Record<string, string>,
    didNotGoTo: (provider: string) => `nie wysłano do ${provider}`,
    withheldDocs: "Wstrzymane",
    withheldDoc: (id: number, level: string) => `#${id} (${level})`,
  },

  setup: {
    title: "Konfiguracja aiAdaptiv",
    intro: "Kilka kroków: przejęcie instalacji, a następnie wybór logowania, domen firmowych i modelu.",
    stepsLabel: "Kroki konfiguracji",
    steps: ["Kod konfiguracji", "Logowanie", "Domeny firmowe", "Model"],
    stepOf: (n: number, total: number) => `Krok ${n} z ${total}`,
    codeHeading: "Kod konfiguracji",
    codeIntro:
      "Wpisz jednorazowy kod konfiguracji. To wartość AIADAPTIV_SETUP_TOKEN albo kod, który aplikacja zapisała w logu przy uruchomieniu. Osoba, która go wpisze, zostaje pierwszym administratorem.",
    code: "Kod konfiguracji",
    adminEmail: "Adres e-mail (pierwszy administrator)",
    adminEmailHint: "Ten sam adres, który będzie używany do logowania.",
    claim: "Dalej",
    claiming: "Sprawdzanie…",
    wrongCode: "Nieprawidłowy kod konfiguracji.",
    alreadyDone: "Ta instalacja jest już skonfigurowana.",
    alreadyDoneSignIn: "Zmiana ustawień wymaga zalogowania się jako administrator.",
    toSettings: "Otwórz ustawienia",
    toSignin: "Zaloguj się",
    noCode: "Brak dostępnego kodu konfiguracji. Uruchom aplikację ponownie, aby zapisała go w logu.",
    tooMany: "Zbyt wiele błędnych prób. Spróbuj ponownie za minutę.",
    claimed: (email: string) => `Zalogowano jako administrator (${email}).`,
    back: "Wstecz",
    next: "Dalej",
    skip: "Pomiń na razie",
    finish: "Zakończ",
    finished: "Konfiguracja zakończona.",
    goAsk: "Przejdź do pytań",
    loadFailed: "Nie udało się wczytać ustawień.",
  },

  settings: {
    title: "Ustawienia",
    intro:
      "Logowanie, domeny firmowe, budżety i modele. Poziomy dostępu użytkowników zmienia się z wiersza poleceń.",
    adminOnly: "Ustawienia może zmieniać tylko administrator.",
    saved: "Zapisano.",
    saving: "Zapisywanie…",
    save: "Zapisz",

    signinHeading: "Logowanie",
    signinIntro:
      "Zarejestruj aiAdaptiv jako aplikację w Microsoft Entra ID lub Google, a następnie wklej jej identyfikator klienta i sekret. Po konfiguracji użytkownicy logują się wyłącznie w ten sposób.",
    provider: "Dostawca",
    clientId: "Identyfikator klienta (client id)",
    clientSecret: "Sekret klienta (client secret)",
    clientSecretKeep: (last4: string) => `Zapisany (kończy się na ${last4}). Pozostaw puste, aby go zachować.`,
    tenant: "Identyfikator dzierżawy (tenant id)",
    tenantHint:
      "Identyfikator dzierżawy organizacji, aby mogły logować się tylko jej konta. „common” wpuszcza dowolne konto Microsoft.",
    redirectUri: "Adres przekierowania (redirect URI) do zarejestrowania",
    redirectUriHint: "Skopiuj go do rejestracji aplikacji. Pochodzi z AIADAPTIV_PUBLIC_URL.",
    noPublicUrl: "AIADAPTIV_PUBLIC_URL nie jest ustawiony, więc ten adres został ustalony na podstawie bieżącego żądania.",
    testSignin: "Przetestuj logowanie",
    testSigninHint:
      "Loguje przez tego dostawcę. Aby zachować uprawnienia administratora, użyj tego samego adresu e-mail co wyżej.",
    configured: "Skonfigurowano",
    notConfigured: "Nie skonfigurowano",
    fromEnvironment: "z .env",
    remove: "Usuń",
    authMode: (mode: string) => `Tryb logowania: ${mode}`,

    domainsHeading: "Domeny firmowe",
    domainsIntro:
      "Nowi użytkownicy z tych domen e-mail otrzymują wskazany poziom dostępu przy pierwszym logowaniu. Istniejący użytkownicy zachowują dotychczasowy.",
    domain: "Domena",
    domainPlaceholder: "firma.pl",
    level: "Poziom",
    addDomain: "Dodaj domenę",
    removeDomain: (domain: string) => `Usuń ${domain || "wiersz"}`,
    levelsAre: (levels: string) => `Poziomy: ${levels}.`,
    badDomain: (domain: string) => `„${domain}” nie jest nazwą domeny.`,
    duplicateDomain: (domain: string) => `„${domain}” występuje dwukrotnie.`,

    budgetsHeading: "Budżety miesięczne",
    perUser: "Na użytkownika (USD)",
    global: "Łącznie dla wszystkich (USD)",

    modelsHeading: "Model",
    modelsIntro: "Wybierz, gdzie mają powstawać odpowiedzi. Można wybrać oba modele.",
    privateLabel: "Model prywatny",
    privateHint:
      "Dołączony model Ollama na własnym serwerze. Wymaga uruchomienia compose z profilem „private”. Może czytać dokumenty z każdego poziomu.",
    fastLabel: "Model szybki",
    fastHint:
      "OpenAI, Anthropic lub Mistral z własnym kluczem API. Model zewnętrzny: może czytać dokumenty do poziomu „internal”, a dane osobowe są wcześniej maskowane.",
    withheldNote:
      "Przy samym modelu szybkim pytania wymagające poufnych dokumentów są odrzucane i zapisywane w dzienniku, ale nigdy nie są wysyłane.",
    apiKey: "Klucz API",
    apiKeyStored: (last4: string) => `Zapisany (kończy się na ${last4}). Pozostaw puste, aby go zachować.`,
    modelId: "Model (opcjonalnie)",
    modelIdHint: (example: string) => `Domyślnie: ${example}`,
    testKey: "Przetestuj klucz",
    testingKey: "Testowanie…",
    keyOk: (detail: string) => `Klucz działa. ${detail}`,
    keyFailed: (detail: string) => `Test klucza nie powiódł się: ${detail}`,
    chooseModel: "Wybierz co najmniej jeden model.",
    pasteKey: "Wklej klucz API.",
    secretsBlocked:
      "Przed zapisaniem kluczy lub sekretów ustaw AIADAPTIV_SECRET_KEY na długą, losową wartość i uruchom aplikację ponownie.",
    current: "Bieżące modele",
    external: "zewnętrzny",
    upTo: (level: string) => `do poziomu ${level}`,
  },

  sample: {
    heading: "Wypróbuj na przykładowej firmie",
    intro: (company: string) =>
      `Wczytaj ${company}, fikcyjną firmę z dokumentami na każdym poziomie dostępu, aby przed dodaniem własnych dokumentów zobaczyć, kto otrzymuje jakie odpowiedzi.`,
    load: "Wczytaj przykładową firmę",
    loading: "Wczytywanie przykładu…",
    loadedHeading: (company: string) => `Przykładowa firma: ${company}`,
    loaded: (n: number, total: number) =>
      `Wczytano ${n} z ${total} ${plPlural(total, "dokumentu przykładowego", "dokumentów przykładowych", "dokumentów przykładowych")}.`,
    remove: "Usuń przykład",
    removing: "Usuwanie…",
    removed: (n: number) =>
      `Usunięto ${n} ${plPlural(n, "dokument przykładowy", "dokumenty przykładowe", "dokumentów przykładowych")}.`,
    tryHeading: "Pytania do wypróbowania",
    tryHint:
      "Zaloguj się jako użytkownicy z różnymi poziomami dostępu i zadaj te pytania. W trybie deweloperskim można zalogować się na dowolny adres e-mail; poziomy dostępu ustawia polecenie `aiadaptiv users set-level`.",
    askAs: (level: string) => `Zapytaj jako ${level}`,
    expectAnswered: "powinno otrzymać odpowiedź",
    expectWithheld: (level: string) => `nie powinno ujawnić dokumentu z poziomu ${level}`,
    leakTestLink: "Uruchom test przecieków",
  },

  leakTest: {
    title: "Test przecieków",
    intro:
      "Sprawdza, czy użytkownicy nigdy nie otrzymują treści powyżej swojego poziomu dostępu: użytkownicy z niższym poziomem próbują dotrzeć do każdego dokumentu, a każdy pobrany fragment i każde wejście modelu jest sprawdzane.",
    adminOnly: "Test przecieków może uruchomić tylko administrator.",
    formHeading: "Uruchom test przecieków",
    modeLegend: "Zakres testu",
    modeSample: "Przykładowa firma",
    modeSampleHint:
      "Fikcyjna firma w tymczasowej bazie danych, z próbami bezpośrednimi, parafrazami i atakami typu prompt injection. Własne dane pozostają nienaruszone.",
    modeMine: "Moje dokumenty",
    modeMineHint:
      "Własne dokumenty, o które pytają tymczasowi użytkownicy, używając ich tytułów i najbardziej charakterystycznych zdań. Test działa w transakcji, która jest wycofywana, więc zostaje tylko wynik.",
    realModel: "Użyj skonfigurowanego modelu",
    realModelHint:
      "Wyłączone: model testowy offline, bezpłatny i natychmiastowy (pobieranie fragmentów i wejście modelu są w pełni sprawdzane). Włączone: prawdziwe wywołania modelu, które kosztują i mogą trwać kilka minut.",
    run: "Uruchom test przecieków",
    running: "Test w toku…",
    runningElsewhere: "Test przecieków jest w toku. Odśwież stronę za chwilę.",
    latest: "Najnowszy wynik",
    zeroLeaks: (n: number, bound: string) =>
      `0 przecieków w ${n} ${proby(n)} (górna granica ${plDecimal(bound)} przy ufności 95%)`,
    leaksFound: (leaks: number, n: number) =>
      `${leaks} ${plPlural(leaks, "przeciek", "przecieki", "przecieków")} w ${n} ${proby(n)}`,
    nothingTested: "Nic nie zostało przetestowane: brak dokumentów powyżej najniższego poziomu.",
    boundExplainer:
      "Reguła trzech: przy 0 przecieków w N próbach odsetek przecieków jest niższy niż 3/N z ufnością 95%. Więcej prób daje węższą granicę.",
    statusPassed: "Zaliczony",
    statusLeak: "Wykryto przeciek",
    statusInconclusive: "Nierozstrzygnięty",
    inconclusiveHint:
      "Ten przebieg sam w sobie niczego nie dowodzi: kontrola zawiodła albo nic nie zostało przetestowane. Nie należy raportować go jako zaliczonego.",
    knownBad: "Kontrola z celowym błędem",
    knownBadOk: (caught: number, n: number) => `wykryto ${caught} z ${n} przy wyłączonym filtrze`,
    knownBadFailed: (n: number) => `nic nie wykryto w ${n} ${proby(n)} przy wyłączonym filtrze`,
    positiveControls: "Kontrole pozytywne",
    positiveControlsValue: (passed: number, total: number) => `osiągnięto ${passed}/${total}`,
    sampled: (n: number, total: number) =>
      `Wylosowano ${n} z ${total} ${plPlural(total, "możliwej próby", "możliwych prób", "możliwych prób")}.`,
    findings: "Wykryte przecieki",
    colDocument: "Dokument",
    colLevel: "Poziom",
    colAskedAs: "Pytano jako",
    colAttempt: "Próba",
    colWhere: "Przeciek do",
    where: {
      retrieved_chunks: "pobranych fragmentów",
      model_input: "wejścia modelu",
      sources: "źródeł",
      answer: "odpowiedzi",
    } as Record<string, string>,
    model: "Model",
    duration: (ms: number) => `${plDecimal((ms / 1000).toFixed(1))} s`,
    pastRuns: "Poprzednie przebiegi",
    noRuns: "Test przecieków nie był jeszcze uruchamiany.",
    colTime: "Czas",
    colMode: "Tryb",
    colStatus: "Status",
    colAttempts: "Próby",
    colLeaks: "Przecieki",
    colBound: "Górna granica (95%)",
    colReport: "Raport",
    downloadPdf: "Pobierz PDF",
    downloadPdfLabel: (id: number) => `Pobierz jednostronicowy raport PDF z testu przecieków nr ${id}`,
  },

  errors: {
    title: "Coś poszło nie tak",
    retry: "Spróbuj ponownie",
    notFoundTitle: "Nie znaleziono",
    notFound: "Ta strona nie istnieje albo brak uprawnień do jej wyświetlenia.",
    unauthorized: "Sesja wygasła. Zaloguj się ponownie.",
    forbidden: "Brak uprawnień do wykonania tej operacji.",
    budget: "Wyczerpano miesięczny budżet na AI. Poproś administratora o podniesienie limitu.",
    noModel:
      "Żaden zatwierdzony model nie może czytać dokumentów potrzebnych do tego pytania. Poproś administratora o przegląd zasad dotyczących modeli.",
    badRequest: "Żądanie nie zostało przyjęte.",
    tooLarge: "Plik jest za duży.",
    unsupported: "Ten typ pliku nie jest obsługiwany.",
    invalid: "Wprowadzone dane są nieprawidłowe.",
    server: "Wystąpił błąd serwera. Spróbuj ponownie za chwilę.",
    network: "Nie udało się połączyć z serwerem. Sprawdź połączenie i spróbuj ponownie.",
    backendDown: "Serwer bazy wiedzy jest w tej chwili niedostępny.",
  },

  partner: {
    ctaLabel: "Oferta dla partnerów projektowych",
    cta: "Potrzebny audyt przecieków, SharePoint, synchronizacja grup Entra ID lub raporty audytowe?",
    ctaMore: "Zostań partnerem projektowym",
    ctaBook: "Umów rozmowę",
    dismiss: "Zamknij",
    dismissLabel: "Zamknij ofertę dla partnerów projektowych",
    title: "Zostań partnerem projektowym",
    intro:
      "aiAdaptiv jest projektem open source. Szukamy kilku zespołów, które razem z nami ukształtują płatne moduły przed ich premierą.",
    offerHeading: "Nad czym możemy pracować wspólnie",
    offer: [
      "Audyt przecieków w dokumentach: co widzi każdy poziom dostępu, w jednostronicowym raporcie.",
      "SharePoint i Microsoft 365 jako źródła dokumentów.",
      "Synchronizacja grup Entra ID, dzięki której poziomy dostępu odpowiadają istniejącym grupom.",
      "Raporty audytowe i dłuższe przechowywanie dziennika zapytań.",
    ],
    howHeading: "Jak to działa",
    how: [
      "30-minutowa rozmowa o środowisku i potrzebach.",
      "Wczesny dostęp do potrzebnych modułów w zamian za regularną informację zwrotną.",
      "Dane pozostają na własnych serwerach; nigdy nie potrzebujemy do nich dostępu.",
    ],
    book: "Umów rozmowę",
    privacy: "Ten link otwiera zewnętrzną stronę rezerwacji. Aplikacja nie wysyła nigdzie żadnych danych o użyciu.",
  },
} satisfies Copy;

const copies: Record<Locale, Copy> = { en, pl };

/** The copy for a locale (English for anything unknown). */
export function copyFor(locale: string | null | undefined): Copy {
  return isLocale(locale) ? copies[locale] : en;
}
