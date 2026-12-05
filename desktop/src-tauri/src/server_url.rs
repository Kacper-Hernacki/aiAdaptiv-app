//! Validation and normalisation of the team server URL.
//!
//! Mirrors `src/serverUrl.ts` (the setup form uses that copy for instant
//! feedback); this one is the authority because the webview is not trusted.

use std::fmt;

use url::Url;

/// Hosts that may use plain http (a server on the same machine).
pub const LOCAL_HTTP_HOSTS: &[&str] = &["localhost", "127.0.0.1"];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UrlError {
    Empty,
    Invalid,
    Scheme,
    Insecure,
    Credentials,
}

impl fmt::Display for UrlError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            UrlError::Empty => "Enter your team server address.",
            UrlError::Invalid => "That does not look like a web address.",
            UrlError::Scheme => "Only http:// and https:// addresses are supported.",
            UrlError::Insecure => {
                "Use https://. Plain http:// is allowed only for localhost and 127.0.0.1."
            }
            UrlError::Credentials => "Remove the user name or password from the address.",
        })
    }
}

impl std::error::Error for UrlError {}

fn is_scheme_like(s: &str) -> bool {
    let mut chars = s.chars();
    matches!(chars.next(), Some(c) if c.is_ascii_alphabetic())
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'))
}

/// Turn user input into a canonical server URL string, e.g.
/// `AI.Company.com/` -> `https://ai.company.com`. See `src/serverUrl.ts`.
pub fn normalise(input: &str) -> Result<String, UrlError> {
    let raw = input.trim();
    if raw.is_empty() {
        return Err(UrlError::Empty);
    }
    if raw.chars().any(char::is_whitespace) {
        return Err(UrlError::Invalid);
    }

    let has_scheme = raw.find("://").is_some_and(|i| is_scheme_like(&raw[..i]));
    let candidate = if has_scheme {
        raw.to_string()
    } else {
        if let Some((before, after)) = raw.split_once(':') {
            // "mailto:x" / "javascript:x" is a scheme; "host:8000" is a port.
            let port_follows = after.starts_with(|c: char| c.is_ascii_digit());
            if is_scheme_like(before) && !port_follows {
                return Err(UrlError::Scheme);
            }
        }
        let host = raw
            .split(['/', ':', '?', '#'])
            .next()
            .unwrap_or_default()
            .to_ascii_lowercase();
        let scheme = if LOCAL_HTTP_HOSTS.contains(&host.as_str()) {
            "http"
        } else {
            "https"
        };
        format!("{scheme}://{raw}")
    };

    let url = Url::parse(&candidate).map_err(|_| UrlError::Invalid)?;
    let scheme = url.scheme();
    if scheme != "https" && scheme != "http" {
        return Err(UrlError::Scheme);
    }
    let host = url
        .host_str()
        .filter(|h| !h.is_empty())
        .ok_or(UrlError::Invalid)?;
    if !url.username().is_empty() || url.password().is_some() {
        return Err(UrlError::Credentials);
    }
    if scheme == "http" && !LOCAL_HTTP_HOSTS.contains(&host) {
        return Err(UrlError::Insecure);
    }

    // `Url` already lowercases scheme/host and drops default ports.
    let port = url.port().map(|p| format!(":{p}")).unwrap_or_default();
    let path = url.path().trim_end_matches('/');
    Ok(format!("{scheme}://{host}{port}{path}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalises_https_addresses() {
        for (input, expected) in [
            ("https://ai.company.com", "https://ai.company.com"),
            ("https://ai.company.com/", "https://ai.company.com"),
            ("  https://ai.company.com  ", "https://ai.company.com"),
            ("ai.company.com", "https://ai.company.com"),
            ("AI.Company.COM/", "https://ai.company.com"),
            ("HTTPS://AI.COMPANY.COM", "https://ai.company.com"),
            ("https://ai.company.com:443", "https://ai.company.com"),
            ("ai.company.com:8443", "https://ai.company.com:8443"),
            ("https://company.com/kb/", "https://company.com/kb"),
            ("https://ai.company.com/?x=1#frag", "https://ai.company.com"),
        ] {
            assert_eq!(normalise(input).as_deref(), Ok(expected), "input {input:?}");
        }
    }

    #[test]
    fn allows_plain_http_only_on_this_machine() {
        for (input, expected) in [
            ("http://localhost:8000/", "http://localhost:8000"),
            ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
            ("localhost:8000", "http://localhost:8000"),
            ("127.0.0.1:8000", "http://127.0.0.1:8000"),
        ] {
            assert_eq!(normalise(input).as_deref(), Ok(expected), "input {input:?}");
        }
        for input in [
            "http://ai.company.com",
            "http://192.168.1.10:8000",
            "http://localhost.evil.com",
            "http://127.0.0.2",
        ] {
            assert_eq!(normalise(input), Err(UrlError::Insecure), "input {input:?}");
        }
    }

    #[test]
    fn rejects_bad_input() {
        for (input, error) in [
            ("", UrlError::Empty),
            ("   ", UrlError::Empty),
            ("ftp://ai.company.com", UrlError::Scheme),
            ("file:///etc/passwd", UrlError::Scheme),
            ("javascript:alert(1)", UrlError::Scheme),
            ("mailto:it@company.com", UrlError::Scheme),
            ("https://user:pass@ai.company.com", UrlError::Credentials),
            ("https://ai company.com", UrlError::Invalid),
            ("https://", UrlError::Invalid),
            ("https://[bad", UrlError::Invalid),
        ] {
            assert_eq!(normalise(input), Err(error), "input {input:?}");
        }
    }
}
