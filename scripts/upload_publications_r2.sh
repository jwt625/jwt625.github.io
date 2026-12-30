#!/bin/bash
# Upload publication PDFs to R2 (served at https://files.outside5sigma.com/publications/).
# Usage: scripts/upload_publications_r2.sh file.pdf [more.pdf ...]
# Every upload goes through cflog.sh and lands in logs/cloudflare/.
cd "$(dirname "$0")/.." || exit 1
printf '%s\0' "$@" | xargs -0 -n1 -P4 bash -c '
  scripts/cflog.sh "upload publication PDF" pnpm --silent dlx wrangler@4.177.0 r2 object put \
    "outside5sigma-files/publications/$(basename "$1")" --file "$1" --content-type application/pdf --remote > /dev/null \
    && echo "ok $(basename "$1")" || echo "FAILED $(basename "$1")"' _
