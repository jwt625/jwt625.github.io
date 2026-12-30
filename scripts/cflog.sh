#!/bin/bash
# Run a Cloudflare command and append it to the audit log.
# Usage: scripts/cflog.sh "reason" command [args...]
# Log: logs/cloudflare/cloudflare_YYYYMMDD.log (local only, git-ignored; holds account ids)
set -o pipefail
export WRANGLER_HIDE_BANNER=true WRANGLER_SEND_METRICS=false
dir="$(cd "$(dirname "$0")/.." && pwd)/logs/cloudflare"
mkdir -p "$dir"
log="$dir/cloudflare_$(date +%Y%m%d).log"
reason="$1"; shift
id="$(date +%H%M%S)-$$"
# Each record is written in one append, matched by id, so parallel runs do not mix.
start="$(printf '=== START %s %s\nreason: %s\ncwd: %s\ncommand:' "$id" "$(date '+%Y-%m-%d %H:%M:%S %z')" "$reason" "$PWD"; printf ' %q' "$@")"
printf '%s\n\n' "$start" >> "$log"
out="$(mktemp)"
# Tokens must never reach the log or the terminal.
"$@" 2>&1 | sed -E 's/(Bearer |token["=: ]+)[A-Za-z0-9._-]{20,}/\1<redacted>/g' | tee "$out"
code=${PIPESTATUS[0]}
end="$(printf -- '--- OUTPUT %s\n' "$id"; cat "$out"; printf '\n=== END %s %s exit=%s' "$id" "$(date '+%Y-%m-%d %H:%M:%S %z')" "$code")"
printf '%s\n\n' "$end" >> "$log"
rm -f "$out"
exit "$code"
