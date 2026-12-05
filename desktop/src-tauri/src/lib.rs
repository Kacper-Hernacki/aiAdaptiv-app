//! aiAdaptiv desktop: a thin client for a team's aiAdaptiv server.
//!
//! The app holds no data, model or server of its own. It remembers one server
//! address and shows that server in a locked-down window. Sign-in, access
//! levels, logging and cost limits all stay on the server.

mod health;
mod nav;
mod server_url;

use std::sync::{Arc, Mutex};

use tauri::menu::{Menu, MenuItem, MenuItemKind, PredefinedMenuItem};
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, Runtime, Url, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_opener::OpenerExt;
use tauri_plugin_store::StoreExt;

use nav::Decision;

const MAIN_WINDOW: &str = "main";
const STORE_FILE: &str = "settings.json";
const SERVER_KEY: &str = "serverUrl";
const CHANGE_SERVER_MENU_ID: &str = "change-server";

/// The configured server, shared with the navigation guard.
#[derive(Clone, Default)]
struct ServerState(Arc<Mutex<Option<Url>>>);

impl ServerState {
    fn get(&self) -> Option<Url> {
        self.0.lock().unwrap_or_else(|e| e.into_inner()).clone()
    }
    fn set(&self, url: Url) {
        *self.0.lock().unwrap_or_else(|e| e.into_inner()) = Some(url);
    }
}

/// Where the bundled setup page is served from (mirrors Tauri's own logic:
/// `devUrl` in development, the `tauri` protocol otherwise).
fn local_app_url<R: Runtime>(app: &AppHandle<R>) -> Url {
    if tauri::is_dev() {
        if let Some(url) = app.config().build.dev_url.clone() {
            return url;
        }
    }
    let url = if cfg!(any(windows, target_os = "android")) {
        "http://tauri.localhost/"
    } else {
        "tauri://localhost/"
    };
    Url::parse(url).expect("static URL")
}

/// Load the saved server, re-validating it in case the file was edited.
fn saved_server<R: Runtime>(app: &AppHandle<R>) -> Option<Url> {
    let store = app.store(STORE_FILE).ok()?;
    let raw = store.get(SERVER_KEY)?;
    let normalised = server_url::normalise(raw.as_str()?).ok()?;
    Url::parse(&normalised).ok()
}

fn open_external<R: Runtime>(app: &AppHandle<R>, url: &Url) {
    if let Err(e) = app.opener().open_url(url.as_str(), None::<&str>) {
        eprintln!("could not open {url} in the system browser: {e}");
    }
}

fn is_local_page<R: Runtime>(webview: &tauri::Webview<R>) -> bool {
    let local = local_app_url(webview.app_handle());
    webview
        .url()
        .is_ok_and(|current| nav::same_origin(&current, &local))
}

/// The saved server address, used to prefill the setup form.
#[tauri::command]
fn current_server(state: tauri::State<'_, ServerState>) -> Option<String> {
    state
        .get()
        .map(|u| u.as_str().trim_end_matches('/').to_string())
}

/// Validate, health-check and save the server, then show it in the window.
#[tauri::command]
async fn connect_server<R: Runtime>(
    app: AppHandle<R>,
    webview: tauri::Webview<R>,
    state: tauri::State<'_, ServerState>,
    url: String,
) -> Result<(), String> {
    // The ACL already limits this command to the local setup page; this is a
    // second lock on the same door.
    if !is_local_page(&webview) {
        return Err("Not allowed from this page.".into());
    }
    let normalised = server_url::normalise(&url).map_err(|e| e.to_string())?;
    health::check(&normalised).await?;

    let server = Url::parse(&normalised).map_err(|e| e.to_string())?;
    let store = app.store(STORE_FILE).map_err(|e| e.to_string())?;
    store.set(SERVER_KEY, normalised.clone());
    store
        .save()
        .map_err(|e| format!("Could not save the server address: {e}"))?;
    state.set(server.clone());

    let window = app
        .get_webview_window(MAIN_WINDOW)
        .ok_or("The main window is gone.")?;
    window.navigate(server).map_err(|e| e.to_string())
}

fn build_main_window<R: Runtime>(app: &AppHandle<R>, state: ServerState) -> tauri::Result<()> {
    let local = vec![local_app_url(app)];
    let start = match state.get() {
        Some(server) => WebviewUrl::External(server),
        None => WebviewUrl::App("index.html".into()),
    };

    let nav_app = app.clone();
    let nav_state = state.clone();
    let popup_app = app.clone();

    WebviewWindowBuilder::new(app, MAIN_WINDOW, start)
        .title("aiAdaptiv")
        .inner_size(1200.0, 800.0)
        .min_inner_size(480.0, 560.0)
        .on_navigation(
            move |url| match nav::decide(url, nav_state.get().as_ref(), &local) {
                Decision::Allow => true,
                Decision::OpenExternal => {
                    open_external(&nav_app, url);
                    false
                }
                Decision::Block => {
                    eprintln!("blocked navigation to {url}");
                    false
                }
            },
        )
        // Never open extra webview windows (window.open / target=_blank):
        // they would escape the guard above. Hand web links to the browser.
        .on_new_window(move |url, _features| {
            if matches!(url.scheme(), "http" | "https" | "mailto" | "tel") {
                open_external(&popup_app, &url);
            }
            NewWindowResponse::Deny
        })
        .build()?;
    Ok(())
}

/// The platform default menu plus "Change server…" at the top of the first
/// submenu (the app menu on macOS, File on Windows).
fn build_menu<R: Runtime>(app: &AppHandle<R>) -> tauri::Result<Menu<R>> {
    let menu = Menu::default(app)?;
    let change = MenuItem::with_id(
        app,
        CHANGE_SERVER_MENU_ID,
        "Change server…",
        true,
        None::<&str>,
    )?;
    let separator = PredefinedMenuItem::separator(app)?;
    match menu.items()?.into_iter().next() {
        Some(MenuItemKind::Submenu(first)) => {
            // macOS: after "About aiAdaptiv" and its separator.
            let position = if cfg!(target_os = "macos") { 2 } else { 0 };
            first.insert_items(&[&change, &separator], position)?;
        }
        _ => menu.prepend(&change)?,
    }
    Ok(menu)
}

fn show_setup<R: Runtime>(app: &AppHandle<R>) {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        if let Err(e) = window.navigate(local_app_url(app)) {
            eprintln!("could not open the setup page: {e}");
        }
        let _ = window.set_focus();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_store::Builder::default().build())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![current_server, connect_server])
        .menu(build_menu)
        .on_menu_event(|app, event| {
            if event.id() == CHANGE_SERVER_MENU_ID {
                show_setup(app);
            }
        })
        .setup(|app| {
            let handle = app.handle();
            let state = ServerState::default();
            if let Some(server) = saved_server(handle) {
                state.set(server);
            }
            app.manage(state.clone());
            build_main_window(handle, state)?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running aiAdaptiv");
}
