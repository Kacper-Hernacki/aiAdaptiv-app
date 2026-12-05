import { invoke } from "@tauri-apps/api/core";
import { ERROR_MESSAGES, normaliseServerUrl } from "./serverUrl";

const form = document.querySelector<HTMLFormElement>("#setup-form")!;
const input = document.querySelector<HTMLInputElement>("#server-url")!;
const button = document.querySelector<HTMLButtonElement>("#connect")!;
const status = document.querySelector<HTMLParagraphElement>("#status")!;

function show(message: string, kind: "info" | "error" = "info"): void {
  status.textContent = message;
  status.dataset.kind = kind;
  input.setAttribute("aria-invalid", String(kind === "error"));
}

async function prefill(): Promise<void> {
  try {
    const current = await invoke<string | null>("current_server");
    if (current) input.value = current;
  } catch {
    // Not fatal: the form still works without a prefilled value.
  }
  input.focus();
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const result = normaliseServerUrl(input.value);
  if (!result.ok) {
    show(ERROR_MESSAGES[result.error], "error");
    return;
  }
  input.value = result.url;
  button.disabled = true;
  show(`Checking ${result.url} …`);
  try {
    // Rust re-validates, checks /healthz, saves the address and navigates
    // this window to the server. Nothing after this line runs on success.
    await invoke("connect_server", { url: result.url });
  } catch (error) {
    show(String(error), "error");
    button.disabled = false;
  }
});

void prefill();
