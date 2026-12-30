#!/bin/bash
# Upload new or changed files in assets/images and assets/doc to Cloudflare R2.
# The pre-push hook runs it for media linked in the pushed commits. By hand:
#   scripts/upload_media_r2.sh            upload everything new
#   scripts/upload_media_r2.sh FILE ...   upload only these
#   scripts/upload_media_r2.sh --dry-run  only list what would be uploaded
# scripts/media_manifest.txt (size, tab, path) records what is on R2. Local only, not in git;
# without it, files are simply uploaded again.
# Never deletes anything. Publication PDFs use upload_publications_r2.sh instead.
cd "$(dirname "$0")/.." || exit 1
manifest=scripts/media_manifest.txt
touch "$manifest"
todo="$(mktemp)"
list_files() {
  if [ "$#" -gt 0 ]; then printf '%s\0' "$@"
  else find assets/images assets/doc -type f ! -name '.DS_Store' ! -path 'assets/doc/publications/*' -print0; fi
}
dry_run=0; if [ "$1" = "--dry-run" ]; then dry_run=1; shift; fi
list_files "$@" \
  | xargs -0 stat -f '%z%t%N' | iconv -f UTF-8-MAC -t UTF-8 | LC_ALL=C sort | LC_ALL=C comm -23 - <(LC_ALL=C sort "$manifest") > "$todo"
count=$(wc -l < "$todo" | tr -d ' ')
echo "$count new or changed files"
if [ "$dry_run" = 1 ] || [ "$count" = 0 ]; then cut -f2 "$todo"; exit 0; fi

upload() {
  local file="${1#*$'\t'}"
  local type; type="$(file -b --mime-type "$file")"
  if scripts/cflog.sh "upload site media" pnpm --silent dlx wrangler@4.177.0 r2 object put \
    "outside5sigma-files/$file" --file "$file" --content-type "$type" --remote > /dev/null; then
    printf '%s\n' "$1" >> scripts/media_manifest.txt; echo "ok $file"
  else echo "FAILED $file"; fi
}
export -f upload
result="$(tr '\n' '\0' < "$todo" | xargs -0 -n1 -P4 bash -c 'upload "$1"' _ | tee /dev/stderr)"
# A changed file has an old line too; keep only the newest line per path.
tail -r "$manifest" | awk -F'\t' '!seen[$2]++' | LC_ALL=C sort -t "$(printf '\t')" -k2 > "$todo" && cp "$todo" "$manifest"
rm -f "$todo"
if grep -q '^FAILED' <<< "$result"; then echo "Some uploads failed; run again before pushing."; exit 1; fi
echo "Done."
