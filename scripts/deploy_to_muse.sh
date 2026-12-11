#!/usr/bin/env bash
# Muse 7 Hardened Deployment Script
# Supports --dry-run, --target <dir> / --dest <dir>, --local-check, and optional TARGET_HOST.

set -euo pipefail

DRY_RUN=0
LOCAL_CHECK=0
WIRE_HOME=0
NO_SHIM=0
TARGET_DIR=""
TARGET_HOST=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --wire-home)
            WIRE_HOME=1
            shift
            ;;
        --no-shim)
            NO_SHIM=1
            shift
            ;;
        --target|--dest)
            TARGET_DIR="$2"
            shift 2
            ;;
        --local-check)
            LOCAL_CHECK=1
            shift
            ;;
        *)
            if [[ -z "$TARGET_DIR" ]]; then
                TARGET_DIR="$1"
            elif [[ -z "$TARGET_HOST" ]]; then
                TARGET_HOST="$1"
            fi
            shift
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

if [[ -z "$TARGET_DIR" ]]; then
    TARGET_DIR="$REPO_ROOT"
fi

echo "[DEPLOY] Source: $REPO_ROOT"
echo "[DEPLOY] Target: $TARGET_DIR"
if [[ $DRY_RUN -eq 1 ]]; then
    echo "[DEPLOY] Mode: DRY-RUN (no changes will be written)"
fi

# 1. Backup timestamped (.backups/<YYYYMMDD_HHMMSS>/) for AGENTS.md, IDENTITY.md, autonomy.yaml if present in target
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$TARGET_DIR/.backups/$TIMESTAMP"

CONFIG_FILES=("AGENTS.md" "IDENTITY.md" "autonomy.yaml")
BACKED_UP=0

for cf in "${CONFIG_FILES[@]}"; do
    src_cf="$TARGET_DIR/$cf"
    if [[ -f "$src_cf" ]]; then
        if [[ $DRY_RUN -eq 0 ]]; then
            mkdir -p "$BACKUP_DIR"
            cp "$src_cf" "$BACKUP_DIR/"
        fi
        BACKED_UP=1
        echo "[BACKUP] Backed up $cf to $BACKUP_DIR/"
    fi
done

# 2. Idempotent rsync without --delete, excluding data/, *.db*, .env*, __pycache__/, *.pyc, .git/, .backups/
RSYNC_OPTS="-a"
if [[ $DRY_RUN -eq 1 ]]; then
    RSYNC_OPTS="-aniv"
fi

if [[ "$REPO_ROOT" != "$TARGET_DIR" ]]; then
    mkdir -p "$TARGET_DIR"
    rsync $RSYNC_OPTS \
        --exclude="data/" \
        --exclude="*.db*" \
        --exclude=".env*" \
        --exclude="__pycache__/" \
        --exclude="*.pyc" \
        --exclude=".git/" \
        --exclude=".backups/" \
        "$REPO_ROOT/" "$TARGET_DIR/"
    echo "[DEPLOY] Rsync sync completed to $TARGET_DIR"
else
    echo "[DEPLOY] Target equals source repo root; skipping rsync copy."
fi

# 3. chmod +x for hooks/*.sh, cli/*.py, scripts/*.sh, and scripts/muse7update (unless --dry-run)
if [[ $DRY_RUN -eq 0 ]]; then
    find "$TARGET_DIR/hooks" -name "*.sh" -exec chmod +x {} + 2>/dev/null || true
    find "$TARGET_DIR/cli" -name "*.py" ! -name "__init__.py" -exec chmod +x {} + 2>/dev/null || true
    find "$TARGET_DIR/scripts" -name "*.sh" -exec chmod +x {} + 2>/dev/null || true
    if [[ -f "$TARGET_DIR/scripts/muse7update" ]]; then
        chmod +x "$TARGET_DIR/scripts/muse7update"
    fi

    # Install command shim if not --no-shim
    if [[ $NO_SHIM -eq 0 ]]; then
        LOCAL_BIN="$HOME/.local/bin"
        mkdir -p "$LOCAL_BIN"
        LOCAL_SHIM="$LOCAL_BIN/muse7update"
        if [[ -f "$TARGET_DIR/scripts/muse7update" ]]; then
            rm -f "$LOCAL_SHIM"
            if ln -s "$TARGET_DIR/scripts/muse7update" "$LOCAL_SHIM" 2>/dev/null; then
                echo "[DEPLOY] Symlinked local shim at $LOCAL_SHIM"
            else
                cat <<EOF > "$LOCAL_SHIM"
#!/usr/bin/env bash
exec "$TARGET_DIR/scripts/muse7update" "\$@"
EOF
                chmod +x "$LOCAL_SHIM"
                echo "[DEPLOY] Installed wrapper local shim at $LOCAL_SHIM"
            fi
        fi

        # Global shim if writable and no non-Muse binary exists
        GLOBAL_SHIM="/usr/local/bin/muse7update"
        if [[ "${MUSE7_NO_GLOBAL_SHIM:-0}" != "1" ]] && [[ -d "/usr/local/bin" && -w "/usr/local/bin" ]]; then
            can_install_global=1
            if [[ -e "$GLOBAL_SHIM" && ! -L "$GLOBAL_SHIM" ]]; then
                if ! grep -q "muse7" "$GLOBAL_SHIM" 2>/dev/null; then
                    can_install_global=0
                fi
            fi
            if [[ $can_install_global -eq 1 ]]; then
                rm -f "$GLOBAL_SHIM" 2>/dev/null || true
                if ln -s "$TARGET_DIR/scripts/muse7update" "$GLOBAL_SHIM" 2>/dev/null; then
                    echo "[DEPLOY] Symlinked global shim at $GLOBAL_SHIM"
                else
                    cat <<EOF > "$GLOBAL_SHIM"
#!/usr/bin/env bash
exec "$TARGET_DIR/scripts/muse7update" "\$@"
EOF
                    chmod +x "$GLOBAL_SHIM"
                    echo "[DEPLOY] Installed wrapper global shim at $GLOBAL_SHIM"
                fi
            fi
        fi
    fi

    echo "[DEPLOY] Executable permissions and shims configured."
fi

# 4. Optional remote push if TARGET_HOST is specified
if [[ -n "$TARGET_HOST" ]] && [[ $DRY_RUN -eq 0 ]]; then
    echo "[DEPLOY] Pushing to remote host: $TARGET_HOST..."
    rsync -az --exclude="data/" --exclude="*.db*" --exclude=".env*" --exclude=".git/" "$TARGET_DIR/" "$TARGET_HOST:$TARGET_DIR/"
fi

# 5. Run python3 ctl doctor --json post-deploy (unless --dry-run / --local-check)
if [[ $DRY_RUN -eq 0 ]] && [[ $LOCAL_CHECK -eq 0 ]]; then
    CTL_PY="$TARGET_DIR/cli/muse7_ctl.py"
    if [[ -f "$CTL_PY" ]]; then
        echo "[DEPLOY] Initializing SQLite FTS5 skill index & capability registry..."
        MUSE7_HOME="$TARGET_DIR" python3 "$CTL_PY" init --json || echo "[DEPLOY] Init step reported a warning."

        echo "[DEPLOY] Running post-deploy health check via doctor..."
        MUSE7_HOME="$TARGET_DIR" python3 "$CTL_PY" doctor --json || echo "[DEPLOY] Doctor check reported non-healthy status."
        
        if [[ $WIRE_HOME -eq 1 ]]; then
            echo "[DEPLOY] Running wire-home integration..."
            python3 "$CTL_PY" wire-home --muse7-home "$TARGET_DIR"
        fi
    fi
elif [[ $DRY_RUN -eq 1 ]] && [[ $WIRE_HOME -eq 1 ]]; then
    CTL_PY="$TARGET_DIR/cli/muse7_ctl.py"
    if [[ -f "$CTL_PY" ]]; then
        echo "[DEPLOY] Running dry-run wire-home integration..."
        python3 "$CTL_PY" wire-home --muse7-home "$TARGET_DIR" --dry-run
    fi
fi

echo "[DEPLOY] Deployment completed successfully!"
