#!/usr/bin/env bash
set -euo pipefail

# Cross-platform installer for the `social-scout` Agent Skill.
# Installs/symlinks into:
#   - OpenAI Codex       (~/.agents/skills/social-scout)
#   - Antigravity/Gemini (~/.agents/skills/social-scout & ~/.gemini/skills/social-scout)
#   - Claude Code        (~/.claude/skills/social-scout)
# Also initializes persistent zero-API-key browser profile & MCP config templates
# under ~/.config/social-scout/ (outside Git).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILL_NAME="social-scout"
SOURCE_DIR="${SCRIPT_DIR}/.agents/skills/${SKILL_NAME}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/${SKILL_NAME}"
BROWSER_PROFILE_DIR="${CONFIG_DIR}/browser-profile"

MODE="symlink"
TARGET_SCOPE="global"
DRY_RUN=0
CLIENTS="all"
PROJECT_DIR=""

usage() {
  cat <<EOF
Usage: ./install.sh [options]

Options:
  --clients <list>     Comma-separated clients: all, codex, claude, antigravity (default: all)
  --copy               Copy files instead of symlinking (default: symlink)
  --project <dir>      Install into a specific project workspace instead of global user dirs
  --dry-run            Show planned actions without modifying the filesystem
  -h, --help           Show this help message

Examples:
  ./install.sh
  ./install.sh --clients codex,claude,antigravity
  ./install.sh --project /path/to/my-workspace --copy
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --clients)
      CLIENTS="$2"
      shift 2
      ;;
    --copy)
      MODE="copy"
      shift
      ;;
    --project)
      TARGET_SCOPE="project"
      PROJECT_DIR="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ ! -f "${SOURCE_DIR}/SKILL.md" ]]; then
  echo "Error: Could not find ${SOURCE_DIR}/SKILL.md" >&2
  exit 1
fi

run_cmd() {
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

install_to_target() {
  local target_parent="$1"
  local target_path="${target_parent}/${SKILL_NAME}"
  local label="$2"

  echo "-> Installing for ${label}: ${target_path}"
  run_cmd mkdir -p "${target_parent}"

  if [[ "${MODE}" == "symlink" ]]; then
    if [[ -L "${target_path}" || -e "${target_path}" ]]; then
      run_cmd rm -rf "${target_path}"
    fi
    run_cmd ln -s "${SOURCE_DIR}" "${target_path}"
  else
    if [[ -L "${target_path}" || -e "${target_path}" ]]; then
      run_cmd rm -rf "${target_path}"
    fi
    run_cmd cp -R "${SOURCE_DIR}" "${target_path}"
  fi
}

should_install() {
  local name="$1"
  [[ "${CLIENTS}" == "all" ]] || [[ ",${CLIENTS}," == *",${name},"* ]]
}

if [[ "${TARGET_SCOPE}" == "project" ]]; then
  if [[ -z "${PROJECT_DIR}" ]]; then
    echo "Error: --project requires a directory path" >&2
    exit 1
  fi
  if should_install "codex" || should_install "antigravity"; then
    install_to_target "${PROJECT_DIR}/.agents/skills" "Codex & Antigravity/Gemini (project)"
  fi
  if should_install "claude"; then
    install_to_target "${PROJECT_DIR}/.claude/skills" "Claude Code (project)"
  fi
else
  if should_install "codex" || should_install "antigravity"; then
    install_to_target "${HOME}/.agents/skills" "Codex & Antigravity/Gemini (global .agents)"
  fi
  if should_install "antigravity"; then
    install_to_target "${HOME}/.gemini/skills" "Antigravity / Gemini CLI (global .gemini)"
  fi
  if should_install "claude"; then
    install_to_target "${HOME}/.claude/skills" "Claude Code (global .claude)"
  fi
fi

# Initialize local config, persistent browser profile dir, & goals profile outside git
echo "-> Checking personal config directory: ${CONFIG_DIR}"
run_cmd mkdir -p "${CONFIG_DIR}"
run_cmd mkdir -p "${BROWSER_PROFILE_DIR}"
run_cmd chmod 700 "${BROWSER_PROFILE_DIR}"

if [[ ! -f "${CONFIG_DIR}/.env" ]]; then
  echo "   Creating ${CONFIG_DIR}/.env from template"
  run_cmd cp "${SCRIPT_DIR}/config/.env.example" "${CONFIG_DIR}/.env"
  run_cmd chmod 600 "${CONFIG_DIR}/.env"
else
  echo "   Keeping existing ${CONFIG_DIR}/.env"
fi

if [[ ! -f "${CONFIG_DIR}/goals.md" ]]; then
  echo "   Creating ${CONFIG_DIR}/goals.md from template"
  run_cmd cp "${SOURCE_DIR}/references/goals-profile.example.md" "${CONFIG_DIR}/goals.md"
else
  echo "   Keeping existing ${CONFIG_DIR}/goals.md"
fi

# Render ready-to-paste persistent Playwright MCP configs with resolved browser profile path
if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "[dry-run] render ${CONFIG_DIR}/mcp-playwright.json and ${CONFIG_DIR}/codex-playwright.toml"
else
  sed "s|REPLACE_WITH_HOME/.config/social-scout/browser-profile|${BROWSER_PROFILE_DIR}|g" \
    "${SCRIPT_DIR}/config/mcp-playwright.json" > "${CONFIG_DIR}/mcp-playwright.json"
  sed "s|REPLACE_WITH_HOME/.config/social-scout/browser-profile|${BROWSER_PROFILE_DIR}|g" \
    "${SCRIPT_DIR}/config/codex-playwright.toml" > "${CONFIG_DIR}/codex-playwright.toml"
fi

echo ""
echo "Done! Next steps (Zero-API-Key Browser-First Setup):"
echo "  1. Persistent browser profile created at: ${BROWSER_PROFILE_DIR}"
echo "     - Antigravity Desktop / Claude Code MCP snippet: ${CONFIG_DIR}/mcp-playwright.json"
echo "     - Codex MCP snippet:                             ${CONFIG_DIR}/codex-playwright.toml"
echo "     (Or use Antigravity Desktop's built-in Browser Agent directly.)"
echo "  2. Edit ${CONFIG_DIR}/goals.md with your personal goals & focus areas."
echo "  3. Verify setup: python3 \"${SOURCE_DIR}/scripts/preflight.py\""
echo "  4. Invoke \`social-scout\` in Codex, Claude Code, or Antigravity/Gemini — log in once per platform and stay signed in!"
