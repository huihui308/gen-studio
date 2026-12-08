#!/usr/bin/env bash
set -euo pipefail

HOME_DIR="${HOME:?HOME is required}"
HOST="${GEN_STUDIO_OPENCODE_HOST:-100.87.176.67}"
PORT="${GEN_STUDIO_OPENCODE_PORT:-4096}"
WORKDIR="${GEN_STUDIO_OPENCODE_WORKDIR:-/mnt/sdb1/agent/david-wiki}"
PASSWORD="${OPENCODE_PASSWORD:-${OPENCODE_SERVER_PASSWORD:-}}"

if [[ -z "$PASSWORD" ]]; then
  echo "OPENCODE_PASSWORD is required" >&2
  exit 64
fi
if [[ -z "$HOST" ]]; then
  echo "GEN_STUDIO_OPENCODE_HOST is required" >&2
  exit 64
fi
case "$PORT" in
  ''|*[!0-9]*)
    echo "GEN_STUDIO_OPENCODE_PORT must be an integer" >&2
    exit 64
    ;;
esac
if (( PORT < 1 || PORT > 65535 )); then
  echo "GEN_STUDIO_OPENCODE_PORT must be between 1 and 65535" >&2
  exit 64
fi
if [[ ! -d "$WORKDIR" ]]; then
  echo "GEN_STUDIO_OPENCODE_WORKDIR is not a directory: $WORKDIR" >&2
  exit 66
fi

export OPENCODE_PASSWORD="$PASSWORD"
cd "$WORKDIR"

candidates=()
if [[ -n "${GEN_STUDIO_OPENCODE_BIN:-}" ]]; then
  candidates+=("$GEN_STUDIO_OPENCODE_BIN")
fi
candidates+=("$HOME_DIR/.opencode/bin/opencode")

desktop_root="$HOME_DIR/.opencode/desktop-ssh"
if [[ -d "$desktop_root" ]]; then
  while IFS= read -r version_dir; do
    [[ -n "$version_dir" ]] || continue
    candidates+=("$desktop_root/$version_dir/opencode")
  done < <(find "$desktop_root" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' \
    | sort -rV)
fi

selected=""
selected_version=""
declare -A seen=()
for candidate in "${candidates[@]}"; do
  [[ -n "$candidate" ]] || continue
  if [[ -n "${seen[$candidate]:-}" ]]; then
    continue
  fi
  seen["$candidate"]=1
  [[ -f "$candidate" && -x "$candidate" ]] || continue
  if ! output="$("$candidate" --version 2>&1)"; then
    continue
  fi
  version="$(printf '%s' "$output" | sed -nE \
    's/.*v?([0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?).*/\1/p' \
    | head -n 1)"
  [[ -n "$version" ]] || continue
  selected="$candidate"
  selected_version="$version"
  break
done

if [[ -z "$selected" ]]; then
  echo "No usable OpenCode binary found under $HOME_DIR/.opencode" >&2
  exit 69
fi

echo "OpenCode server: $selected_version"
echo "Binary: $selected"
exec "$selected" serve --hostname "$HOST" --port "$PORT"
