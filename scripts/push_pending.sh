#!/usr/bin/env bash
set -euo pipefail

# Push pending drafts/commits to origin/main using $GH_PUSH_TOKEN via a
# temporary GIT_ASKPASS helper (never written to git config, CLI args, or logs).
# Falls back to plain `git push origin main` when GH_PUSH_TOKEN is unset or fails.

REMOTE="${1:-origin}"
BRANCH="${2:-main}"

if [[ -n "${GH_PUSH_TOKEN:-}" ]]; then
  echo "GH_PUSH_TOKEN_SET=yes"
  umask 077
  ASKPASS_SCRIPT="$(mktemp "${TMPDIR:-/tmp}/git-askpass-XXXXXX.sh")"
  trap 'rm -f "${ASKPASS_SCRIPT:-}"' EXIT INT TERM

  cat > "$ASKPASS_SCRIPT" <<'EOF'
#!/usr/bin/env sh
case "$1" in
  *Username*|*username*) printf '%s\n' 'x-access-token' ;;
  *Password*|*password*) printf '%s\n' "${GH_PUSH_TOKEN}" ;;
  *) printf '\n' ;;
esac
EOF
  chmod 700 "$ASKPASS_SCRIPT"

  export GH_PUSH_TOKEN

  echo "Pushing to ${REMOTE}/${BRANCH} using GH_PUSH_TOKEN via GIT_ASKPASS..."
  if GIT_ASKPASS="$ASKPASS_SCRIPT" GIT_TERMINAL_PROMPT=0 \
    git \
      -c credential.helper= \
      -c credential.https://github.com.helper= \
      push "$REMOTE" "$BRANCH"; then
    exit 0
  fi

  echo "Warning: push with GH_PUSH_TOKEN failed; falling back to git push ${REMOTE} ${BRANCH}..." >&2
else
  echo "GH_PUSH_TOKEN_SET=no"
fi

if command -v gh >/dev/null 2>&1; then
  gh auth setup-git >/dev/null 2>&1 || true
fi

echo "Pushing to ${REMOTE}/${BRANCH} using default git credentials..."
git push "$REMOTE" "$BRANCH"
