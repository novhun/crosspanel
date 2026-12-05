#!/usr/bin/env bash
# ==============================================================================
# CrossPanel Version Manager & Feature History Generator
# Synchronizes and bumps CrossPanel's semantic version (X.Y.Z) across:
#   - backend/app/core/config.py   (Settings.VERSION — API, CLI, logs)
#   - frontend/src/routes/about.tsx (About page version pill)
#   - desktop.py                   (Desktop info & About dialog)
#
# And generates release history (new features, why updated, fixes) into:
#   - version_feature/v<VERSION>.md
#   - version_feature/HISTORY.md
# Uses Antigravity CLI (`agy`) when available, or falls back to Python analyzer
# (zero external dependencies) when no AI CLI is present on the current OS.
#
# Usage:
#   ./version.sh                     Interactive prompt (defaults to patch)
#   ./version.sh show                Show current version and tracked files
#   ./version.sh notes               Generate release notes for current version
#   ./version.sh patch               Bump patch  (1.0.0 -> 1.0.1)
#   ./version.sh minor               Bump minor  (1.0.0 -> 1.1.0)
#   ./version.sh major               Bump major  (1.0.0 -> 2.0.0)
#   ./version.sh 1.2.3               Set explicit version (leading 'v' optional)
#
# Options:
#   --ai auto|agy|python|none        Release notes engine (default: auto)
#   --no-notes                       Skip generating version_feature/ history
#   -m, --note "<text>"              Reason / summary for why this update happened
#   -n, --dry-run                    Preview changes without modifying files
#   -c, --commit                     Git add & commit version bump + history
#   -t, --tag                        Create annotated git tag v<NEW_VERSION>
#   -p, --push                       Push commit/tag to origin (with --commit/--tag)
#   -h, --help                       Show this help message
# ==============================================================================

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_FILE="$ROOT_DIR/backend/app/core/config.py"
ABOUT_FILE="$ROOT_DIR/frontend/src/routes/about.tsx"
DESKTOP_FILE="$ROOT_DIR/desktop.py"
NOTES_SCRIPT="$ROOT_DIR/scripts/version_notes.py"
FEATURE_DIR="$ROOT_DIR/version_feature"

# Colors (disabled when stdout is not a TTY)
if [ -t 1 ]; then
  C_RESET='\033[0m'
  C_BOLD='\033[1m'
  C_CYAN='\033[0;36m'
  C_GREEN='\033[0;32m'
  C_YELLOW='\033[0;33m'
  C_RED='\033[0;31m'
else
  C_RESET=''
  C_BOLD=''
  C_CYAN=''
  C_GREEN=''
  C_YELLOW=''
  C_RED=''
fi

usage() {
  cat <<'EOF'
CrossPanel Version Manager & Feature History Generator

Usage:
  ./version.sh [action] [options]

Actions:
  (none)            Interactive menu (or 'patch' when non-interactive)
  show | current    Display current version across tracked files
  notes | changelog Generate release history for the current version only
  patch             Increment patch version (X.Y.Z -> X.Y.(Z+1))
  minor             Increment minor version (X.Y.Z -> X.(Y+1).0)
  major             Increment major version (X.Y.Z -> (X+1).0.0)
  X.Y.Z | vX.Y.Z    Set an explicit semantic version

Options:
  --ai <mode>       Release notes generator: auto (default: agy -> python),
                    agy, python, or none
  --no-notes        Skip saving release history to version_feature/
  -m, --note <text> Optional note explaining why this update/fix was made
  -n, --dry-run     Show what would change without editing files
  -c, --commit      Stage updated files (+ version_feature/) and commit
  -t, --tag         Create annotated git tag v<version>
  -p, --push        Push commit and/or tag to origin (requires --commit or --tag)
  -h, --help        Show this help message

Examples:
  ./version.sh patch
  ./version.sh minor -m "Add Windows native installers and AI support" --commit --tag
  ./version.sh patch --ai python
  ./version.sh notes
  ./version.sh 2.0.0 --dry-run
EOF
}

die() {
  printf '%bError:%b %s\n' "$C_RED" "$C_RESET" "$*" >&2
  exit 1
}

read_current_version() {
  [ -f "$CONFIG_FILE" ] || die "Config file not found: $CONFIG_FILE"
  local ver
  ver="$(tr -d '\r' < "$CONFIG_FILE" | sed -nE 's/^[[:space:]]*VERSION:[[:space:]]*str[[:space:]]*=[[:space:]]*"([0-9]+\.[0-9]+\.[0-9]+)".*/\1/p' | head -n 1)"
  [ -n "$ver" ] || die "Could not parse VERSION from $CONFIG_FILE"
  printf '%s' "$ver"
}

validate_semver() {
  printf '%s' "$1" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'
}

calc_bump() {
  local current="$1"
  local kind="$2"
  local major minor patch
  IFS='.' read -r major minor patch <<< "$current"

  case "$kind" in
    patch) printf '%d.%d.%d' "$major" "$minor" "$((patch + 1))" ;;
    minor) printf '%d.%d.0'  "$major" "$((minor + 1))" ;;
    major) printf '%d.0.0'   "$((major + 1))" ;;
    *)     die "Unknown bump type: $kind" ;;
  esac
}

find_python() {
  if [ -x "$ROOT_DIR/backend/venv/bin/python" ]; then
    printf '%s' "$ROOT_DIR/backend/venv/bin/python"
    return 0
  fi
  if [ -x "$ROOT_DIR/backend/venv/Scripts/python.exe" ]; then
    printf '%s' "$ROOT_DIR/backend/venv/Scripts/python.exe"
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi
  if command -v python >/dev/null 2>&1; then
    command -v python
    return 0
  fi
  return 1
}

show_versions() {
  local cfg_ver about_ver desk_json_ver desk_about_ver
  cfg_ver="$(read_current_version)"
  printf '%bCrossPanel Version:%b %bv%s%b\n\n' "$C_BOLD" "$C_RESET" "$C_CYAN" "$cfg_ver" "$C_RESET"
  printf 'Tracked files:\n'
  printf '  - backend/app/core/config.py   : v%s\n' "$cfg_ver"

  if [ -f "$ABOUT_FILE" ]; then
    about_ver="$(tr -d '\r' < "$ABOUT_FILE" | sed -nE 's/.*<Pill[[:space:]]+tone="muted">v([0-9]+\.[0-9]+\.[0-9]+)<\/Pill>.*/\1/p' | head -n 1)"
    printf '  - frontend/src/routes/about.tsx: v%s\n' "${about_ver:-not found}"
  fi

  if [ -f "$DESKTOP_FILE" ]; then
    desk_json_ver="$(tr -d '\r' < "$DESKTOP_FILE" | sed -nE 's/^[[:space:]]*"version":[[:space:]]*"([0-9]+\.[0-9]+\.[0-9]+)".*/\1/p' | head -n 1)"
    desk_about_ver="$(tr -d '\r' < "$DESKTOP_FILE" | sed -nE 's/^[[:space:]]*"Version:[[:space:]]*([0-9]+\.[0-9]+\.[0-9]+).*/\1/p' | head -n 1)"
    printf '  - desktop.py (desktop info)    : v%s\n' "${desk_json_ver:-not found}"
    printf '  - desktop.py (about dialog)    : v%s\n' "${desk_about_ver:-not found}"
  fi

  if [ -d "$FEATURE_DIR" ]; then
    local hist_count
    hist_count="$(find "$FEATURE_DIR" -maxdepth 1 -type f -name 'v*.md' 2>/dev/null | wc -l | tr -d ' ')"
    printf '\nRelease history (%s): %s version file(s)\n' "version_feature/" "$hist_count"
  fi

  local agy_bin py_bin
  agy_bin="$(command -v agy 2>/dev/null || true)"
  py_bin="$(find_python 2>/dev/null || true)"
  printf 'Notes generator:\n'
  if [ -n "$agy_bin" ]; then
    printf '  - AI CLI   : %bavailable%b (%s)\n' "$C_GREEN" "$C_RESET" "$agy_bin"
  else
    printf '  - AI CLI   : %bnot installed%b (will fall back to Python analyzer)\n' "$C_YELLOW" "$C_RESET"
  fi
  if [ -n "$py_bin" ]; then
    printf '  - Python   : %bavailable%b (%s)\n' "$C_GREEN" "$C_RESET" "$py_bin"
  else
    printf '  - Python   : %bnot installed%b (will use shell fallback)\n' "$C_YELLOW" "$C_RESET"
  fi
}

# Portable in-place sed replacement (works on GNU Linux, macOS BSD, Git Bash)
replace_in_file() {
  local file="$1"
  local expr="$2"
  local tmp="${file}.version.tmp.$$"

  sed -E "$expr" "$file" > "$tmp"
  if cmp -s "$file" "$tmp"; then
    rm -f "$tmp"
    return 1
  fi
  mv "$tmp" "$file"
  return 0
}

# Generate feature & fix release notes into version_feature/
# Uses scripts/version_notes.py (agy CLI -> built-in Python analyzer),
# with a shell fallback if Python is unavailable on the OS.
generate_release_notes() {
  local old_ver="$1"
  local new_ver="$2"
  local bump_type="$3"

  if [ "$AI_MODE" = "none" ]; then
    return 0
  fi

  local py_bin=""
  if py_bin="$(find_python 2>/dev/null)" && [ -f "$NOTES_SCRIPT" ]; then
    local py_args=(
      "$NOTES_SCRIPT"
      --root "$ROOT_DIR"
      --old-version "$old_ver"
      --new-version "$new_ver"
      --bump-type "$bump_type"
      --ai "$AI_MODE"
    )
    [ -n "$USER_NOTE" ] && py_args+=(--note "$USER_NOTE")
    [ "$DRY_RUN" -eq 1 ] && py_args+=(--dry-run)
    "$py_bin" "${py_args[@]}"
    return $?
  fi

  # Fallback when Python is not installed on the current OS
  local note_file="$FEATURE_DIR/v${new_ver}.md"
  local history_file="$FEATURE_DIR/HISTORY.md"
  local today
  today="$(date +%Y-%m-%d)"

  if [ "$DRY_RUN" -eq 1 ]; then
    printf '  %b[dry-run]%b Would write: version_feature/v%s.md (shell fallback)\n' "$C_YELLOW" "$C_RESET" "$new_ver"
    printf '  %b[dry-run]%b Would update: version_feature/HISTORY.md\n' "$C_YELLOW" "$C_RESET"
    return 0
  fi

  mkdir -p "$FEATURE_DIR"
  local git_log_out=""
  if command -v git >/dev/null 2>&1 && git -C "$ROOT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git_log_out="$(git -C "$ROOT_DIR" log -n 20 --pretty=format:'- `%h` (%ad) — %s' --date=short 2>/dev/null || true)"
  fi

  local ai_body=""
  local gen_label="shell-fallback"
  if { [ "$AI_MODE" = "auto" ] || [ "$AI_MODE" = "agy" ]; } && command -v agy >/dev/null 2>&1; then
    printf '  %b[ai]%b Running Antigravity CLI (agy) to generate v%s release notes...\n' "$C_CYAN" "$C_RESET" "$new_ver"
    local prompt="Write concise Markdown release notes for CrossPanel v${new_ver} (from v${old_ver}, ${bump_type}) with sections '## Summary', '## What's New & Features', and '## Why Updated & Fixes' based only on the commits provided on stdin."
    if ai_body="$(printf 'Author note: %s\n\nCommits:\n%s\n' "$USER_NOTE" "$git_log_out" | agy -p "$prompt" 2>/dev/null)" && [ -n "$ai_body" ]; then
      gen_label="agy-cli"
      printf '  %b[ai]%b Completed via Antigravity CLI (agy)\n' "$C_GREEN" "$C_RESET"
    else
      printf '  %b[ai]%b agy CLI did not return notes — using shell git-log fallback\n' "$C_YELLOW" "$C_RESET"
    fi
  elif [ "$AI_MODE" = "auto" ] || [ "$AI_MODE" = "agy" ]; then
    printf '  %b[ai]%b agy CLI not found on this OS — using shell git-log fallback\n' "$C_YELLOW" "$C_RESET"
  fi

  {
    printf '# CrossPanel v%s\n\n' "$new_ver"
    printf '> **Release Date:** %s  \n' "$today"
    printf '> **Previous Version:** `v%s` (`%s`)  \n' "$old_ver" "$bump_type"
    printf '> **Generator:** `%s`\n\n' "$gen_label"
    if [ -n "$ai_body" ]; then
      printf '%s\n\n' "$ai_body"
    else
      printf '## Summary\n'
      printf 'CrossPanel **v%s** (updated from `v%s` via `%s`).\n\n' "$new_ver" "$old_ver" "$bump_type"
      if [ -n "$USER_NOTE" ]; then
        printf '## Why Updated & Fixes\n- %s\n\n' "$USER_NOTE"
      fi
    fi
    if [ -n "$git_log_out" ]; then
      printf '## Commits\n%s\n' "$git_log_out"
    fi
  } > "$note_file"

  if [ ! -f "$history_file" ]; then
    printf '# CrossPanel Version & Feature History\n\n' > "$history_file"
  fi
  printf '\n### [v%s](./v%s.md) — %s\n- **Change:** `v%s` -> `v%s` (`%s`) · **Generator:** `%s`\n' \
    "$new_ver" "$new_ver" "$today" "$old_ver" "$new_ver" "$bump_type" "$gen_label" >> "$history_file"

  printf '  %b[saved]%b version_feature/v%s.md\n' "$C_GREEN" "$C_RESET" "$new_ver"
  printf '  %b[saved]%b version_feature/HISTORY.md\n' "$C_GREEN" "$C_RESET"
}

ACTION=""
DRY_RUN=0
DO_COMMIT=0
DO_TAG=0
DO_PUSH=0
AI_MODE="auto"
USER_NOTE=""

while [ "$#" -gt 0 ]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --show)
      ACTION="show"
      ;;
    --ai)
      shift
      [ "$#" -gt 0 ] || die "--ai requires a value: auto, agy, python, or none"
      case "$1" in
        auto|agy|python|none) AI_MODE="$1" ;;
        *) die "Invalid --ai mode '$1'. Expected: auto, agy, python, or none." ;;
      esac
      ;;
    --ai=*)
      AI_MODE="${1#*=}"
      case "$AI_MODE" in
        auto|agy|python|none) ;;
        *) die "Invalid --ai mode '$AI_MODE'. Expected: auto, agy, python, or none." ;;
      esac
      ;;
    --no-notes)
      AI_MODE="none"
      ;;
    -m|--note)
      shift
      [ "$#" -gt 0 ] || die "--note requires a text argument"
      USER_NOTE="$1"
      ;;
    --note=*)
      USER_NOTE="${1#*=}"
      ;;
    -n|--dry-run)
      DRY_RUN=1
      ;;
    -c|--commit)
      DO_COMMIT=1
      ;;
    -t|--tag)
      DO_TAG=1
      ;;
    -p|--push)
      DO_PUSH=1
      ;;
    -*)
      die "Unknown option: $1 (run './version.sh --help' for usage)"
      ;;
    *)
      if [ -n "$ACTION" ]; then
        die "Unexpected extra argument: $1"
      fi
      ACTION="$1"
      ;;
  esac
  shift
done

CURRENT_VERSION="$(read_current_version)"

if [ "$ACTION" = "show" ] || [ "$ACTION" = "current" ]; then
  show_versions
  exit 0
fi

if [ "$ACTION" = "notes" ] || [ "$ACTION" = "changelog" ]; then
  [ "$AI_MODE" = "none" ] && AI_MODE="auto"
  printf '%bGenerating release history for CrossPanel v%s...%b\n' "$C_BOLD" "$CURRENT_VERSION" "$C_RESET"
  generate_release_notes "$CURRENT_VERSION" "$CURRENT_VERSION" "notes"
  exit 0
fi

# Interactive prompt when invoked without an action on a terminal
if [ -z "$ACTION" ]; then
  if [ -t 0 ]; then
    NEXT_PATCH="$(calc_bump "$CURRENT_VERSION" patch)"
    NEXT_MINOR="$(calc_bump "$CURRENT_VERSION" minor)"
    NEXT_MAJOR="$(calc_bump "$CURRENT_VERSION" major)"

    printf '%bCurrent CrossPanel version:%b %bv%s%b\n\n' "$C_BOLD" "$C_RESET" "$C_CYAN" "$CURRENT_VERSION" "$C_RESET"
    printf 'Select version bump:\n'
    printf '  1) patch  (%s -> %s)  [default]\n' "$CURRENT_VERSION" "$NEXT_PATCH"
    printf '  2) minor  (%s -> %s)\n' "$CURRENT_VERSION" "$NEXT_MINOR"
    printf '  3) major  (%s -> %s)\n' "$CURRENT_VERSION" "$NEXT_MAJOR"
    printf '  4) custom (enter X.Y.Z)\n'
    printf '  5) notes  (generate history for v%s only)\n' "$CURRENT_VERSION"
    printf '  0) cancel\n\n'
    printf 'Choice [1]: '
    read -r choice
    choice="${choice:-1}"

    case "$choice" in
      1|patch) ACTION="patch" ;;
      2|minor) ACTION="minor" ;;
      3|major) ACTION="major" ;;
      4|custom)
        printf 'Enter new version (X.Y.Z): '
        read -r ACTION
        ;;
      5|notes|changelog)
        if [ -z "$USER_NOTE" ]; then
          printf 'Optional reason/summary for this release (Enter to auto-detect): '
          read -r USER_NOTE
        fi
        generate_release_notes "$CURRENT_VERSION" "$CURRENT_VERSION" "notes"
        exit 0
        ;;
      0|q|quit|cancel)
        printf 'Cancelled.\n'
        exit 0
        ;;
      *)
        die "Invalid choice: $choice"
        ;;
    esac

    if [ "$AI_MODE" != "none" ] && [ -z "$USER_NOTE" ]; then
      printf 'Optional reason/note for why updating (Enter to auto-detect): '
      read -r USER_NOTE
    fi
  else
    ACTION="patch"
  fi
fi

# Resolve target version & bump type
BUMP_TYPE="custom"
case "$ACTION" in
  patch|minor|major)
    BUMP_TYPE="$ACTION"
    NEW_VERSION="$(calc_bump "$CURRENT_VERSION" "$ACTION")"
    ;;
  *)
    NEW_VERSION="${ACTION#v}"
    validate_semver "$NEW_VERSION" || die "Invalid version '$ACTION'. Expected patch, minor, major, notes, show, or semantic version X.Y.Z."
    ;;
esac

if [ "$NEW_VERSION" = "$CURRENT_VERSION" ]; then
  printf '%bVersion is already v%s.%b Nothing to bump.\n' "$C_YELLOW" "$CURRENT_VERSION" "$C_RESET"
  exit 0
fi

printf '%bCrossPanel version bump:%b v%s -> %bv%s%b\n' \
  "$C_BOLD" "$C_RESET" "$CURRENT_VERSION" "$C_GREEN" "$NEW_VERSION" "$C_RESET"

UPDATED_FILES=()

if [ "$DRY_RUN" -eq 1 ]; then
  printf '%b[dry-run]%b Would update:\n' "$C_YELLOW" "$C_RESET"
  [ -f "$CONFIG_FILE" ]  && printf '  - backend/app/core/config.py\n'
  [ -f "$ABOUT_FILE" ]   && printf '  - frontend/src/routes/about.tsx\n'
  [ -f "$DESKTOP_FILE" ] && printf '  - desktop.py\n'
  generate_release_notes "$CURRENT_VERSION" "$NEW_VERSION" "$BUMP_TYPE"
  [ "$DO_COMMIT" -eq 1 ] && printf '%b[dry-run]%b Would commit: chore: bump version to v%s\n' "$C_YELLOW" "$C_RESET" "$NEW_VERSION"
  [ "$DO_TAG" -eq 1 ]    && printf '%b[dry-run]%b Would create git tag: v%s\n' "$C_YELLOW" "$C_RESET" "$NEW_VERSION"
  [ "$DO_PUSH" -eq 1 ]   && printf '%b[dry-run]%b Would push to origin\n' "$C_YELLOW" "$C_RESET"
  exit 0
fi

# 1. backend/app/core/config.py
if replace_in_file "$CONFIG_FILE" "s/^([[:space:]]*VERSION:[[:space:]]*str[[:space:]]*=[[:space:]]*\")[0-9]+\.[0-9]+\.[0-9]+(\")/\1${NEW_VERSION}\2/"; then
  UPDATED_FILES+=("backend/app/core/config.py")
  printf '  %b[updated]%b backend/app/core/config.py\n' "$C_GREEN" "$C_RESET"
else
  die "Failed to update VERSION in $CONFIG_FILE"
fi

# 2. frontend/src/routes/about.tsx
if [ -f "$ABOUT_FILE" ]; then
  if replace_in_file "$ABOUT_FILE" "s/(<Pill[[:space:]]+tone=\"muted\">)v[0-9]+\.[0-9]+\.[0-9]+(<\/Pill>)/\1v${NEW_VERSION}\2/"; then
    UPDATED_FILES+=("frontend/src/routes/about.tsx")
    printf '  %b[updated]%b frontend/src/routes/about.tsx\n' "$C_GREEN" "$C_RESET"
  else
    printf '  %b[skipped]%b frontend/src/routes/about.tsx (pattern not matched or already v%s)\n' "$C_YELLOW" "$C_RESET" "$NEW_VERSION"
  fi
fi

# 3. desktop.py
if [ -f "$DESKTOP_FILE" ]; then
  DESK_CHANGED=0
  if replace_in_file "$DESKTOP_FILE" "s/^([[:space:]]*\"version\":[[:space:]]*\")[0-9]+\.[0-9]+\.[0-9]+(\")/\1${NEW_VERSION}\2/"; then
    DESK_CHANGED=1
  fi
  if replace_in_file "$DESKTOP_FILE" "s/^([[:space:]]*\"Version:[[:space:]]*)[0-9]+\.[0-9]+\.[0-9]+/\1${NEW_VERSION}/"; then
    DESK_CHANGED=1
  fi
  if [ "$DESK_CHANGED" -eq 1 ]; then
    UPDATED_FILES+=("desktop.py")
    printf '  %b[updated]%b desktop.py\n' "$C_GREEN" "$C_RESET"
  else
    printf '  %b[skipped]%b desktop.py (pattern not matched or already v%s)\n' "$C_YELLOW" "$C_RESET" "$NEW_VERSION"
  fi
fi

# 4. Generate feature & fix release history in version_feature/
if [ "$AI_MODE" != "none" ]; then
  generate_release_notes "$CURRENT_VERSION" "$NEW_VERSION" "$BUMP_TYPE"
  [ -f "$FEATURE_DIR/v${NEW_VERSION}.md" ] && UPDATED_FILES+=("version_feature/v${NEW_VERSION}.md")
  [ -f "$FEATURE_DIR/HISTORY.md" ] && UPDATED_FILES+=("version_feature/HISTORY.md")
fi

# Optional git commit / tag / push
if [ "$DO_COMMIT" -eq 1 ] || [ "$DO_TAG" -eq 1 ] || [ "$DO_PUSH" -eq 1 ]; then
  command -v git >/dev/null 2>&1 || die "git is not installed."
  git -C "$ROOT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1 || die "Not inside a git repository."
fi

if [ "$DO_COMMIT" -eq 1 ]; then
  git -C "$ROOT_DIR" add -- "${UPDATED_FILES[@]}"
  git -C "$ROOT_DIR" commit -m "chore: bump version to v${NEW_VERSION}"
  printf '  %b[git]%b Committed version bump v%s\n' "$C_CYAN" "$C_RESET" "$NEW_VERSION"
fi

if [ "$DO_TAG" -eq 1 ]; then
  if git -C "$ROOT_DIR" rev-parse "v${NEW_VERSION}" >/dev/null 2>&1; then
    die "Git tag v${NEW_VERSION} already exists."
  fi
  git -C "$ROOT_DIR" tag -a "v${NEW_VERSION}" -m "Release v${NEW_VERSION}"
  printf '  %b[git]%b Created tag v%s\n' "$C_CYAN" "$C_RESET" "$NEW_VERSION"
fi

if [ "$DO_PUSH" -eq 1 ]; then
  if [ "$DO_COMMIT" -eq 1 ]; then
    git -C "$ROOT_DIR" push
  fi
  if [ "$DO_TAG" -eq 1 ]; then
    git -C "$ROOT_DIR" push origin "v${NEW_VERSION}"
  fi
  if [ "$DO_COMMIT" -eq 0 ] && [ "$DO_TAG" -eq 0 ]; then
    printf '%bNote:%b --push has no effect without --commit or --tag.\n' "$C_YELLOW" "$C_RESET"
  fi
fi

printf '\n%bDone!%b CrossPanel is now at %bv%s%b.\n' "$C_GREEN" "$C_RESET" "$C_BOLD" "$NEW_VERSION" "$C_RESET"
