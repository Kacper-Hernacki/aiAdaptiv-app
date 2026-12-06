#!/bin/sh
# aiAdaptiv app installer (convenience path; docs/install.md has the manual one).
#
# Downloads docker-compose.yml and .env.template for one pinned release,
# verifies them against the release's SHA256SUMS, creates .env (never
# overwrites an existing one), then runs `docker compose up -d`.
#
#   sh install.sh [--yes] [--print] [--private | --api-key] [--dir DIR] [--version X.Y.Z]
#
# POSIX sh, no sudo, safe to run again (re-running upgrades the compose file
# to the pinned version and keeps your .env).

set -eu

# Stamped by the release workflow.
AIADAPTIV_VERSION="${AIADAPTIV_VERSION:-0.1.0}"
REPO="Kacper-Hernacki/aiAdaptiv-app"
INSTALL_DIR="${AIADAPTIV_DIR:-./aiadaptiv}"
ASSUME_YES=0
PRINT_ONLY=0
MODE=""

usage() {
    cat <<USAGE
Usage: sh install.sh [options]

  --yes            do not ask; use the defaults (private model)
  --print          print the commands instead of running them
  --private        use a private local model (Ollama, about 1 GB download)
  --api-key        use a hosted model with an API key (set it in .env)
  --dir DIR        install directory (default: ./aiadaptiv)
  --version X.Y.Z  release to install (default: $AIADAPTIV_VERSION)
  -h, --help       this help
USAGE
}

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --yes|-y) ASSUME_YES=1 ;;
        --print) PRINT_ONLY=1 ;;
        --private) MODE=private ;;
        --api-key) MODE=api ;;
        --dir) [ $# -ge 2 ] || die "--dir needs a value"; INSTALL_DIR=$2; shift ;;
        --version) [ $# -ge 2 ] || die "--version needs a value"; AIADAPTIV_VERSION=${2#v}; shift ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; die "unknown option: $1" ;;
    esac
    shift
done

case "$AIADAPTIV_VERSION" in
    *[!0-9A-Za-z.+-]*|"") die "invalid version: $AIADAPTIV_VERSION" ;;
esac

BASE_URL="${AIADAPTIV_RELEASE_URL:-https://github.com/$REPO/releases/download/v$AIADAPTIV_VERSION}"

# Run a command, or only print it with --print. Every step is shown.
run() {
    if [ "$PRINT_ONLY" -eq 1 ]; then
        say "$*"
    else
        say "+ $*"
        "$@"
    fi
}

# --- Prerequisites -------------------------------------------------------------

if command -v curl >/dev/null 2>&1; then
    FETCH="curl -fsSL -o"
elif command -v wget >/dev/null 2>&1; then
    FETCH="wget -q -O"
else
    die "curl or wget is required"
fi

if command -v sha256sum >/dev/null 2>&1; then
    SHA_CHECK="sha256sum -c"
elif command -v shasum >/dev/null 2>&1; then
    SHA_CHECK="shasum -a 256 -c"
else
    die "sha256sum or shasum is required to verify the download"
fi

if [ "$PRINT_ONLY" -eq 0 ]; then
    command -v docker >/dev/null 2>&1 || die "Docker is not installed: https://docs.docker.com/engine/install/"
    docker compose version >/dev/null 2>&1 \
        || die "Docker Compose v2 is required (the 'docker compose' plugin)"
    docker info >/dev/null 2>&1 \
        || die "cannot reach the Docker daemon as $(id -un). Start Docker, or add this user to the 'docker' group (this script never uses sudo)."
fi

random_hex() {
    # $1 = number of random bytes
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex "$1"
    else
        od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'
    fi
}

# Set KEY=VALUE in an env file (replaces the existing KEY= line).
set_env() {
    _file=$1 _key=$2 _val=$3
    awk -v k="$_key" -v v="$_val" '
        BEGIN { done = 0 }
        index($0, k "=") == 1 { print k "=" v; done = 1; next }
        { print }
        END { if (!done) print k "=" v }
    ' "$_file" > "$_file.tmp"
    mv "$_file.tmp" "$_file"
}

get_env() {
    # Print the value of KEY in an env file (empty if unset).
    sed -n "s/^$2=//p" "$1" | tail -n 1
}

ask_mode() {
    if [ -n "$MODE" ]; then return; fi
    if [ "$ASSUME_YES" -eq 1 ] || [ ! -r /dev/tty ]; then
        MODE=private
        return
    fi
    say ""
    say "Which model should answer questions?"
    say "  1) Private local model (Ollama; nothing leaves this machine; ~1 GB download)"
    say "  2) Hosted model with an API key (OpenAI, Anthropic, ...; set the key in .env)"
    printf 'Choose [1]: '
    read -r _choice </dev/tty || _choice=""
    case "$_choice" in
        2) MODE=api ;;
        *) MODE=private ;;
    esac
}

# --- Download and verify ---------------------------------------------------------

say "aiAdaptiv app $AIADAPTIV_VERSION -> $INSTALL_DIR"
if [ "$PRINT_ONLY" -eq 1 ]; then
    say "# --print: these are the commands; nothing is run."
fi

run mkdir -p "$INSTALL_DIR" "$INSTALL_DIR/config" "$INSTALL_DIR/reports" "$INSTALL_DIR/data"

if [ "$PRINT_ONLY" -eq 1 ]; then
    TMP_DIR="$INSTALL_DIR/.download"
    run mkdir -p "$TMP_DIR"
else
    TMP_DIR=$(mktemp -d "${TMPDIR:-/tmp}/aiadaptiv.XXXXXX")
    trap 'rm -rf "$TMP_DIR"' EXIT
    trap 'exit 1' INT TERM
fi

for f in SHA256SUMS docker-compose.yml .env.template; do
    # shellcheck disable=SC2086  # FETCH is a command with its flags
    run $FETCH "$TMP_DIR/$f" "$BASE_URL/$f"
done

# Keep only the lines for the files we use, and require both to be listed.
if [ "$PRINT_ONLY" -eq 1 ]; then
    say "grep -E '  (docker-compose.yml|\\.env\\.template)\$' $TMP_DIR/SHA256SUMS > $TMP_DIR/SHA256SUMS.needed"
    say "(cd $TMP_DIR && $SHA_CHECK SHA256SUMS.needed)"
else
    grep -E '^[0-9a-f]{64}  (docker-compose\.yml|\.env\.template)$' "$TMP_DIR/SHA256SUMS" \
        > "$TMP_DIR/SHA256SUMS.needed" || true
    [ "$(wc -l < "$TMP_DIR/SHA256SUMS.needed" | tr -d ' ')" -eq 2 ] \
        || die "SHA256SUMS does not list docker-compose.yml and .env.template"
    say "+ $SHA_CHECK SHA256SUMS.needed"
    # shellcheck disable=SC2086
    (cd "$TMP_DIR" && $SHA_CHECK SHA256SUMS.needed) \
        || die "checksum mismatch: the download is corrupt or was tampered with; nothing was installed"
fi

# The compose file and template are ours: replace them (keep a backup if changed).
if [ "$PRINT_ONLY" -eq 0 ] && [ -f "$INSTALL_DIR/docker-compose.yml" ] \
    && ! cmp -s "$TMP_DIR/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml"; then
    run cp "$INSTALL_DIR/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml.bak"
fi
run cp "$TMP_DIR/docker-compose.yml" "$INSTALL_DIR/docker-compose.yml"
run cp "$TMP_DIR/.env.template" "$INSTALL_DIR/.env.template"

# --- .env (never overwritten) ------------------------------------------------------

ENV_FILE="$INSTALL_DIR/.env"
if [ -e "$ENV_FILE" ]; then
    say "Keeping the existing $ENV_FILE (not changed)."
else
    ask_mode
    if [ "$MODE" = private ]; then PROFILES=db,private; else PROFILES=db; fi
    if [ "$PRINT_ONLY" -eq 1 ]; then
        say "cp $INSTALL_DIR/.env.template $ENV_FILE && chmod 600 $ENV_FILE"
        say "# then set in $ENV_FILE:"
        say "#   AIADAPTIV_SECRET_KEY=\$(openssl rand -hex 32)"
        say "#   AIADAPTIV_SETUP_TOKEN=\$(openssl rand -hex 16)"
        say "#   POSTGRES_PASSWORD=\$(openssl rand -hex 24)"
        say "#   COMPOSE_PROFILES=$PROFILES"
    else
        umask 077
        cp "$INSTALL_DIR/.env.template" "$ENV_FILE.new"
        chmod 600 "$ENV_FILE.new"
        set_env "$ENV_FILE.new" AIADAPTIV_SECRET_KEY "$(random_hex 32)"
        set_env "$ENV_FILE.new" AIADAPTIV_SETUP_TOKEN "$(random_hex 16)"
        set_env "$ENV_FILE.new" POSTGRES_PASSWORD "$(random_hex 24)"
        set_env "$ENV_FILE.new" COMPOSE_PROFILES "$PROFILES"
        # `ln` fails if .env appeared meanwhile, so an existing .env is never replaced.
        if ln "$ENV_FILE.new" "$ENV_FILE" 2>/dev/null; then
            say "Created $ENV_FILE with new secrets (mode 600)."
        else
            say "Keeping the existing $ENV_FILE (not changed)."
        fi
        rm -f "$ENV_FILE.new"
        if [ "$MODE" = api ]; then
            say "Hosted model: add your provider key to $ENV_FILE (e.g. OPENAI_API_KEY=...)"
            say "and a policy that lists the model (docs/models.md) before asking questions."
        fi
    fi
fi

# --- Start -----------------------------------------------------------------------

if [ "$PRINT_ONLY" -eq 0 ] && [ "$ASSUME_YES" -eq 0 ] && [ -r /dev/tty ]; then
    printf 'Start aiAdaptiv app now with docker compose up -d? [Y/n] '
    read -r _go </dev/tty || _go=""
    case "$_go" in
        n|N|no|NO)
            say "Not started. Later: cd $INSTALL_DIR && docker compose up -d"
            exit 0
            ;;
    esac
fi

run docker compose --project-directory "$INSTALL_DIR" -f "$INSTALL_DIR/docker-compose.yml" up -d

if [ "$PRINT_ONLY" -eq 1 ]; then
    exit 0
fi

URL=$(get_env "$ENV_FILE" AIADAPTIV_PUBLIC_URL)
TOKEN=$(get_env "$ENV_FILE" AIADAPTIV_SETUP_TOKEN)
say ""
say "aiAdaptiv app is starting: ${URL:-http://localhost:3000}"
if [ -n "$TOKEN" ]; then
    say "Setup code (enter it in the first-run wizard): $TOKEN"
fi
say "Logs: cd $INSTALL_DIR && docker compose logs -f app"
