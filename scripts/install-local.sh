#!/usr/bin/env bash
# Install the web skill for Claude Code or Codex.
# Usage: bash scripts/install-local.sh [--claude | --codex]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_DIR="${REPO_ROOT}/web"

case "${1:-}" in
  --claude) PLATFORM="claude" ;;
  --codex)  PLATFORM="codex" ;;
  *)
    echo "Which platform?"
    echo "  1) Claude Code  (~/.claude/skills/web)"
    echo "  2) Codex        (~/.codex/skills/web)"
    printf "Enter 1 or 2: "
    read -r choice
    case "${choice}" in
      1) PLATFORM="claude" ;;
      2) PLATFORM="codex" ;;
      *) echo "Invalid choice. Use --claude or --codex." >&2; exit 1 ;;
    esac
    ;;
esac

if [[ "${PLATFORM}" == "claude" ]]; then
  SKILLS_HOME="${CLAUDE_HOME:-${HOME}/.claude}/skills"
else
  SKILLS_HOME="${CODEX_HOME:-${HOME}/.codex}/skills"
fi
TARGET_DIR="${SKILLS_HOME}/web"

mkdir -p "${SKILLS_HOME}"
if [[ -e "${TARGET_DIR}" ]]; then
  printf "%s exists. Overwrite? (your logs/ folder is kept) [y/N] " "${TARGET_DIR}"
  read -r confirm
  [[ "${confirm}" =~ ^[yY] ]] || { echo "Aborted." >&2; exit 1; }
  cp "${SOURCE_DIR}/SKILL.md" "${SOURCE_DIR}/web.py" "${TARGET_DIR}/"
else
  cp -R "${SOURCE_DIR}" "${TARGET_DIR}"
fi
chmod +x "${TARGET_DIR}/web.py"

# SKILL.md uses the Claude Code path. Point it at the Codex folder.
if [[ "${PLATFORM}" == "codex" ]]; then
  sed -i.bak "s#~/.claude/skills/web#${TARGET_DIR/#$HOME/~}#g" "${TARGET_DIR}/SKILL.md"
  rm -f "${TARGET_DIR}/SKILL.md.bak"
fi

echo "Installed to ${TARGET_DIR}"
echo
echo "Next:"
echo "  1. Install uv if you do not have it: https://docs.astral.sh/uv/"
echo "  2. Put your API keys in ~/.env (template: ${REPO_ROOT}/.env.example)"
echo "  3. Check:  uv run ${TARGET_DIR}/web.py providers"
