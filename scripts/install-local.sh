#!/usr/bin/env bash
# Install the web skill for Claude Code or Codex.
# Usage: bash scripts/install-local.sh [--claude | --codex | --agents]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SOURCE_DIR="${REPO_ROOT}/web"

case "${1:-}" in
  --claude) PLATFORM="claude" ;;
  --codex)  PLATFORM="codex" ;;
  --agents) PLATFORM="agents" ;;
  *)
    echo "Which platform?"
    echo "  1) Claude Code  (~/.claude/skills/web)"
    echo "  2) Codex        (~/.codex/skills/web)"
    echo "  3) Shared       (~/.agents/skills/web, read by Antigravity agy)"
    printf "Enter 1, 2 or 3: "
    read -r choice
    case "${choice}" in
      1) PLATFORM="claude" ;;
      2) PLATFORM="codex" ;;
      3) PLATFORM="agents" ;;
      *) echo "Invalid choice. Use --claude, --codex or --agents." >&2; exit 1 ;;
    esac
    ;;
esac

if [[ "${PLATFORM}" == "claude" ]]; then
  SKILLS_HOME="${CLAUDE_HOME:-${HOME}/.claude}/skills"
elif [[ "${PLATFORM}" == "codex" ]]; then
  SKILLS_HOME="${CODEX_HOME:-${HOME}/.codex}/skills"
else
  SKILLS_HOME="${HOME}/.agents/skills"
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

# SKILL.md uses the Claude Code path. Point it at the folder we installed to.
if [[ "${PLATFORM}" != "claude" ]]; then
  sed -i.bak "s#~/.claude/skills/web#${TARGET_DIR/#$HOME/~}#g" "${TARGET_DIR}/SKILL.md"
  rm -f "${TARGET_DIR}/SKILL.md.bak"
fi

echo "Installed to ${TARGET_DIR}"
echo
echo "Next:"
echo "  1. Install uv if you do not have it: https://docs.astral.sh/uv/"
echo "  2. Put your API keys in ~/.env (template: ${REPO_ROOT}/.env.example)"
echo "  3. Check:  uv run ${TARGET_DIR}/web.py providers"
