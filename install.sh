#!/bin/sh
set -eu
#
# Install or upgrade the OscarEight skill for your coding agent. Copies the
# skill folder into the agent's skills directory, where it is found on the
# next session. No plugin, no marketplace, no Node. The skill needs python3.
#
# One-liner (asks which agent when run in a terminal; Claude Code otherwise):
#   curl -LsSf https://oscareight.app/install.sh | sh
#
# Pick the agent up front:
#   curl -LsSf https://oscareight.app/install.sh | sh -s -- --agent codex
#
#   agent      global                       in a project (--local)
#   claude     ~/.claude/skills             .claude/skills          Claude Code (default)
#   agents     ~/.agents/skills             .agents/skills          shared: Codex, Gemini, Copilot, Cursor, OpenCode
#   codex      ~/.agents/skills             .agents/skills          ChatGPT & Codex
#   gemini     ~/.gemini/skills             .gemini/skills          Gemini CLI
#   copilot    ~/.copilot/skills            .github/skills          GitHub Copilot, VS Code
#   cursor     ~/.cursor/skills             .cursor/skills          Cursor
#   opencode   ~/.config/opencode/skills    .opencode/skills        OpenCode
#
# For one project only:
#   curl -LsSf https://oscareight.app/install.sh | sh -s -- --local
#
# Any folder:
#   curl -LsSf https://oscareight.app/install.sh | sh -s -- --dir ~/somewhere/skills
#
# Environment: OSCAREIGHT_SKILL_DIR (same as --dir), OSCAREIGHT_REF (branch or tag).
# Re-running it upgrades. Plain POSIX sh on purpose: `curl | sh` runs
# under dash on Debian/Ubuntu.

REPO="n-dimitrov/oscareight-site"
REF="${OSCAREIGHT_REF:-main}"

fail() {
  echo "$*" >&2
  exit 1
}

# --- options ---------------------------------------------------------
AGENT=""; LOCAL=0; DIR="${OSCAREIGHT_SKILL_DIR:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --agent) [ $# -ge 2 ] || fail "--agent needs a name (claude, agents, codex, gemini, copilot, cursor, opencode)"; AGENT="$2"; shift ;;
    --agent=*) AGENT="${1#--agent=}" ;;
    --local) LOCAL=1 ;;
    --dir) [ $# -ge 2 ] || fail "--dir needs a path"; DIR="$2"; shift ;;
    --dir=*) DIR="${1#--dir=}" ;;
    -h|--help) sed -n '3,30p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) fail "Unknown option: $1 (try --agent, --local, --dir)" ;;
  esac
  shift
done

# The skills folder for an agent: global, or inside the current project.
skills_dir() {
  case "$1" in
    claude)   [ "$LOCAL" = 1 ] && echo "$PWD/.claude/skills"   || echo "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills" ;;
    agents|codex) [ "$LOCAL" = 1 ] && echo "$PWD/.agents/skills" || echo "$HOME/.agents/skills" ;;
    gemini)   [ "$LOCAL" = 1 ] && echo "$PWD/.gemini/skills"   || echo "$HOME/.gemini/skills" ;;
    copilot)  [ "$LOCAL" = 1 ] && echo "$PWD/.github/skills"   || echo "$HOME/.copilot/skills" ;;
    cursor)   [ "$LOCAL" = 1 ] && echo "$PWD/.cursor/skills"   || echo "$HOME/.cursor/skills" ;;
    opencode) [ "$LOCAL" = 1 ] && echo "$PWD/.opencode/skills" || echo "${XDG_CONFIG_HOME:-$HOME/.config}/opencode/skills" ;;
    *) return 1 ;;
  esac
}

# No agent and no folder given: ask, when there is a terminal to ask on.
# Piped from curl, stdin is the script itself, so the answer comes from /dev/tty.
if [ -z "$DIR" ] && [ -z "$AGENT" ]; then
  if [ -t 1 ] && { : < /dev/tty; } 2>/dev/null; then
    echo "Where should the OscarEight skill go?"
    echo "  1) Claude Code                 $(LOCAL=$LOCAL skills_dir claude)"
    echo "  2) Shared .agents folder       $(LOCAL=$LOCAL skills_dir agents)   (Codex, Gemini CLI, Copilot, Cursor, OpenCode)"
    echo "  3) Gemini CLI                  $(LOCAL=$LOCAL skills_dir gemini)"
    echo "  4) GitHub Copilot / VS Code    $(LOCAL=$LOCAL skills_dir copilot)"
    echo "  5) Cursor                      $(LOCAL=$LOCAL skills_dir cursor)"
    echo "  6) OpenCode                    $(LOCAL=$LOCAL skills_dir opencode)"
    echo "  7) Another folder"
    printf "Choice [1]: "
    read -r choice < /dev/tty || choice=""
    case "${choice:-1}" in
      1) AGENT=claude ;; 2) AGENT=agents ;; 3) AGENT=gemini ;; 4) AGENT=copilot ;; 5) AGENT=cursor ;; 6) AGENT=opencode ;;
      7) printf "Skills folder: "; read -r DIR < /dev/tty; [ -n "$DIR" ] || fail "No folder given." ;;
      *) fail "Not an option: $choice" ;;
    esac
  else
    AGENT=claude
  fi
fi
if [ -z "$DIR" ]; then
  DIR="$(skills_dir "$AGENT")" || fail "Unknown agent: $AGENT (claude, agents, codex, gemini, copilot, cursor, opencode)"
fi
case "$DIR" in "~"*) DIR="$HOME${DIR#\~}" ;; esac
DEST="$DIR/oscareight"

command -v curl >/dev/null 2>&1 || fail "curl is required to download the skill."
command -v tar >/dev/null 2>&1 || fail "tar is required to unpack the skill."

# --- download --------------------------------------------------------
TMP="$(mktemp -d 2>/dev/null || mktemp -d -t oscareight)"
trap 'rm -rf "$TMP"' EXIT INT TERM

echo "Downloading the OscarEight skill ($REF)..."
curl -fsSL "https://github.com/$REPO/archive/refs/heads/$REF.tar.gz" -o "$TMP/src.tgz" ||
  curl -fsSL "https://github.com/$REPO/archive/refs/tags/$REF.tar.gz" -o "$TMP/src.tgz" ||
  fail "Couldn't download https://github.com/$REPO ($REF)."
tar -xzf "$TMP/src.tgz" -C "$TMP"

SRC="$(ls -d "$TMP"/*/skills/oscareight 2>/dev/null | head -n1 || true)"
[ -n "$SRC" ] && [ -f "$SRC/SKILL.md" ] || fail "The download has no skills/oscareight/SKILL.md; is $REF right?"
VERSION="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$TMP"/*/.claude-plugin/plugin.json 2>/dev/null | head -n1 || true)"

# --- install ---------------------------------------------------------
# Replace the folder wholesale, but only one that is ours, so a typo in
# --dir cannot wipe something else.
if [ -d "$DEST" ]; then
  [ -f "$DEST/SKILL.md" ] || fail "$DEST exists and is not an OscarEight skill folder. Remove it or pick another --dir."
  rm -rf "$DEST"
fi
mkdir -p "$DEST"
cp -R "$SRC"/. "$DEST"/
chmod +x "$DEST/scripts/oscareight.py"

echo "Installed OscarEight skill${VERSION:+ $VERSION} to $DEST"

command -v python3 >/dev/null 2>&1 || echo "Note: the skill needs python3, which was not found on this machine."

# Both the Claude Code plugin and the copied skill would answer the same questions; say so once.
if [ "${AGENT:-}" = claude ] && grep -rqs '"oscareight@oscareight"' "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/plugins" 2>/dev/null; then
  echo "Note: the oscareight plugin is installed too. Remove one of them: /plugin uninstall oscareight@oscareight, or rm -r $DEST"
fi

cat <<TXT

Next: open a new session of your agent and ask "which Best Picture winners haven't I watched?".
The first time, your browser opens: sign in with Google and press Approve.
TXT
