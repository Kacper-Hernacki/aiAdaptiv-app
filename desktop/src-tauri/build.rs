fn main() {
    // Declaring the app commands makes Tauri enforce the ACL on them: a page
    // may call a command only if a capability grants `allow-<command>`. Only
    // the local setup page gets one (capabilities/setup.json).
    let attributes = tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["current_server", "connect_server"]),
    );
    tauri_build::try_build(attributes).expect("failed to run tauri-build");
}
