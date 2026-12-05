//! `GET <server>/healthz` check, done from Rust so the server needs no CORS
//! headers for the app.

use std::time::Duration;

use serde::Deserialize;

const TIMEOUT: Duration = Duration::from_secs(10);
const MAX_BODY_BYTES: usize = 64 * 1024;

#[derive(Deserialize)]
struct Health {
    status: String,
}

/// Check that a response body is the JSON `{"status":"ok"}` (extra fields allowed).
pub fn body_is_ok(body: &[u8]) -> bool {
    serde_json::from_slice::<Health>(body).is_ok_and(|h| h.status == "ok")
}

/// The health endpoint for a normalised server URL (which has no trailing slash).
pub fn healthz_url(server: &str) -> String {
    format!("{server}/healthz")
}

/// Returns `Ok(())` when the server answers HTTP 200 with `{"status":"ok"}`.
pub async fn check(server: &str) -> Result<(), String> {
    let url = healthz_url(server);
    let client = reqwest::Client::builder()
        .timeout(TIMEOUT)
        // A redirect usually means a wrong address or a login wall in front
        // of the server; report it instead of following it.
        .redirect(reqwest::redirect::Policy::none())
        .user_agent(concat!("aiAdaptiv-desktop/", env!("CARGO_PKG_VERSION")))
        .build()
        .map_err(|e| format!("Could not start the connection check: {e}"))?;

    let response = client.get(&url).send().await.map_err(|e| {
        if e.is_timeout() {
            format!(
                "{server} did not answer within {} seconds.",
                TIMEOUT.as_secs()
            )
        } else if e.is_connect() {
            format!("Could not reach {server}. Check the address and your network or VPN.")
        } else {
            format!("Could not reach {server}: {e}")
        }
    })?;

    let status = response.status();
    if status.is_redirection() {
        return Err(format!(
            "{url} redirects (HTTP {}). Enter the server's final address.",
            status.as_u16()
        ));
    }
    if status != reqwest::StatusCode::OK {
        return Err(format!(
            "{url} answered HTTP {}. Is this an aiAdaptiv server?",
            status.as_u16()
        ));
    }
    if response
        .content_length()
        .is_some_and(|len| len > MAX_BODY_BYTES as u64)
    {
        return Err(format!(
            "{url} did not return an aiAdaptiv health response."
        ));
    }
    let body = response
        .bytes()
        .await
        .map_err(|e| format!("Could not read the answer from {url}: {e}"))?;
    if body.len() > MAX_BODY_BYTES || !body_is_ok(&body) {
        return Err(format!(
            "{url} did not return an aiAdaptiv health response."
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_status_ok() {
        assert!(body_is_ok(br#"{"status":"ok"}"#));
        assert!(body_is_ok(br#"{ "status": "ok", "version": "0.3.0" }"#));
    }

    #[test]
    fn rejects_anything_else() {
        assert!(!body_is_ok(br#"{"status":"degraded"}"#));
        assert!(!body_is_ok(br#"{"ok":true}"#));
        assert!(!body_is_ok(b"ok"));
        assert!(!body_is_ok(b"<html>Sign in</html>"));
        assert!(!body_is_ok(b""));
    }

    #[test]
    fn builds_the_health_url() {
        assert_eq!(
            healthz_url("https://ai.company.com"),
            "https://ai.company.com/healthz"
        );
        assert_eq!(
            healthz_url("https://company.com/kb"),
            "https://company.com/kb/healthz"
        );
    }
}
