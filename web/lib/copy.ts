/**
 * All user-facing English copy. To add Polish later, add a `pl` object with
 * the same shape (`satisfies Copy`) and pick one per request.
 */

export const en = {
  appName: "aiAdaptiv",
  appTagline: "Team knowledge base",
  skipToContent: "Skip to content",
  loading: "Loading…",

  nav: {
    label: "Main",
    ask: "Ask",
    documents: "Documents",
    log: "Log",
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
};

export type Copy = typeof en;

/** The active copy. Swap per locale once more languages exist. */
export const t: Copy = en;
