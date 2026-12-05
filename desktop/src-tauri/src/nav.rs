//! Navigation allow-list for the main window.
//!
//! The window may show only: the local setup page, the configured team server
//! (same origin), and the Microsoft / Google sign-in pages the server redirects
//! to. Everything else is handed to the system browser or blocked.

use url::Url;

/// Identity-provider hosts the sign-in flow may redirect through (https only).
pub const SIGN_IN_HOSTS: &[&str] = &["login.microsoftonline.com", "accounts.google.com"];

/// Schemes the system may open in another app when a page links to them.
const EXTERNAL_SCHEMES: &[&str] = &["http", "https", "mailto", "tel"];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Decision {
    /// Load the URL in the app window.
    Allow,
    /// Cancel the navigation and open the URL in the system browser / app.
    OpenExternal,
    /// Cancel the navigation and do nothing.
    Block,
}

/// Same scheme, host and (effective) port. `Url::origin()` is opaque for
/// custom schemes such as `tauri://localhost`, so compare the parts directly.
pub fn same_origin(a: &Url, b: &Url) -> bool {
    a.scheme() == b.scheme()
        && a.host_str() == b.host_str()
        && a.port_or_known_default() == b.port_or_known_default()
}

/// Decide what to do with a navigation of the main window to `target`.
///
/// * `server` — the configured team server, if any (only its origin matters).
/// * `local` — the URL(s) the bundled setup page is served from.
pub fn decide(target: &Url, server: Option<&Url>, local: &[Url]) -> Decision {
    if local.iter().any(|l| same_origin(target, l)) {
        return Decision::Allow;
    }
    if let Some(server) = server {
        if same_origin(target, server) {
            return Decision::Allow;
        }
    }
    match target.scheme() {
        "https"
            if target.port().is_none()
                && target
                    .host_str()
                    .is_some_and(|h| SIGN_IN_HOSTS.contains(&h)) =>
        {
            Decision::Allow
        }
        // Blank frames carry no content of their own.
        "about" if matches!(target.path(), "blank" | "srcdoc") => Decision::Allow,
        // blob: URLs created by the server page (e.g. a generated download).
        "blob" => match (Url::parse(target.path()), server) {
            (Ok(inner), Some(server)) if same_origin(&inner, server) => Decision::Allow,
            _ => Decision::Block,
        },
        scheme if EXTERNAL_SCHEMES.contains(&scheme) => Decision::OpenExternal,
        // file:, data:, javascript:, custom app schemes, ...
        _ => Decision::Block,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn u(s: &str) -> Url {
        Url::parse(s).unwrap()
    }

    fn local() -> Vec<Url> {
        vec![u("tauri://localhost/")]
    }

    fn decide_with_server(target: &str) -> Decision {
        decide(&u(target), Some(&u("https://ai.company.com")), &local())
    }

    #[test]
    fn allows_the_configured_server_origin() {
        for target in [
            "https://ai.company.com/",
            "https://ai.company.com/ask?q=1#x",
            "https://ai.company.com:443/auth/microsoft/callback?code=abc",
            "https://AI.COMPANY.COM/docs",
        ] {
            assert_eq!(decide_with_server(target), Decision::Allow, "{target}");
        }
    }

    #[test]
    fn server_lookalikes_open_externally() {
        for target in [
            "http://ai.company.com/",           // scheme downgrade
            "https://ai.company.com:8443/",     // other port
            "https://ai.company.com.evil.com/", // suffix trick
            "https://evil.com/ai.company.com",  // path trick
            "https://sub.ai.company.com/",      // subdomain
            "https://company.com/",             // parent domain
        ] {
            assert_eq!(
                decide_with_server(target),
                Decision::OpenExternal,
                "{target}"
            );
        }
    }

    #[test]
    fn allows_sign_in_providers_over_https_only() {
        for target in [
            "https://login.microsoftonline.com/tenant/oauth2/v2.0/authorize?x=1",
            "https://accounts.google.com/o/oauth2/v2/auth?x=1",
        ] {
            assert_eq!(decide_with_server(target), Decision::Allow, "{target}");
        }
        for target in [
            "http://login.microsoftonline.com/",
            "https://login.microsoftonline.com:8443/",
            "https://login.microsoftonline.com.evil.com/",
            "https://evil.accounts.google.com/",
            "https://google.com/",
            "https://login.live.com/",
        ] {
            assert_eq!(
                decide_with_server(target),
                Decision::OpenExternal,
                "{target}"
            );
        }
    }

    #[test]
    fn allows_the_local_setup_page() {
        assert_eq!(
            decide_with_server("tauri://localhost/index.html"),
            Decision::Allow
        );
        let windows_local = vec![u("http://tauri.localhost/")];
        assert_eq!(
            decide(&u("http://tauri.localhost/"), None, &windows_local),
            Decision::Allow
        );
        let dev_local = vec![u("http://localhost:1420/")];
        assert_eq!(
            decide(&u("http://localhost:1420/index.html"), None, &dev_local),
            Decision::Allow
        );
        // A different custom-scheme host is not the setup page.
        assert_eq!(decide_with_server("tauri://evil/"), Decision::Block);
    }

    #[test]
    fn without_a_server_only_local_and_sign_in_load() {
        let none = |t: &str| decide(&u(t), None, &local());
        assert_eq!(none("tauri://localhost/"), Decision::Allow);
        assert_eq!(none("https://ai.company.com/"), Decision::OpenExternal);
        assert_eq!(none("https://accounts.google.com/"), Decision::Allow);
    }

    #[test]
    fn hands_mail_and_phone_links_to_the_system() {
        assert_eq!(
            decide_with_server("mailto:it@company.com"),
            Decision::OpenExternal
        );
        assert_eq!(
            decide_with_server("tel:+48123456789"),
            Decision::OpenExternal
        );
    }

    #[test]
    fn blocks_dangerous_or_unknown_schemes() {
        for target in [
            "file:///etc/passwd",
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "ftp://ai.company.com/",
            "ms-settings:privacy",
            "about:config",
        ] {
            assert_eq!(decide_with_server(target), Decision::Block, "{target}");
        }
    }

    #[test]
    fn blank_frames_and_server_blobs_load() {
        assert_eq!(decide_with_server("about:blank"), Decision::Allow);
        assert_eq!(decide_with_server("about:srcdoc"), Decision::Allow);
        assert_eq!(
            decide_with_server("blob:https://ai.company.com/1b7e-41c3"),
            Decision::Allow
        );
        assert_eq!(
            decide_with_server("blob:https://evil.com/1b7e"),
            Decision::Block
        );
        assert_eq!(
            decide(&u("blob:https://ai.company.com/1b7e"), None, &local()),
            Decision::Block
        );
    }
}
