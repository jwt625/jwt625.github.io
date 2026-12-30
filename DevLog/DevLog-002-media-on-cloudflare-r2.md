# DevLog-002: images and documents moved to Cloudflare R2

Date: 2026-12-29
Status: media verified on R2; removed from git

## TODO

- [x] Copy `assets/images`, `assets/doc` and all publication PDFs to R2, verify by checksum
- [x] Rewrite media links at build time, redirect old URLs
- [x] Stop tracking media in git
- [ ] Make the redirect permanent (301) after it has run without problems
- [ ] Two images were already broken before the move: `assets/images/2024/zhiyuan_lingxi_01.jfif` (OFS-9; a `.PNG`
      exists) and `assets/images/2026/CES2026/IMG_3267.jpg` (file is `.JPG`)

## Why

Builds took 9-11 min, of which Jekyll was about 1 min. The rest was checkout, artifact upload and deploy of about
4.6 GB on every push. The 2026-11-10 deploy failed at 10 min.

## How it works

- Bucket `outside5sigma-files`, served at `https://files.outside5sigma.com`, same paths as the repo.
- Posts keep `/assets/images/...` and `/assets/doc/...`. `_includes/media-urls.html` rewrites them in production
  builds. Used by the default layout, `data/*.json` and `assets/css/projects-timeline.css`. Local builds use local files.
- A Cloudflare redirect rule (302) sends old `outside5sigma.com/assets/{images,doc}/` URLs to R2.
- One rate limiting rule covers paths starting with `/publications/`: 50 requests per 10 s per IP. It triggers with a
  lag of several seconds, so short bursts pass.

## New images

```
scripts/upload_media_r2.sh --dry-run
scripts/upload_media_r2.sh
```

Git hooks do this for media linked in new lines (enable once per clone: `git config core.hooksPath scripts/hooks`):

- pre-commit: stops the commit if a linked file is missing or has the wrong case. No network.
- pre-push: same check on the pushed commits, then uploads new files. Stops the push if an upload fails.

Unlinked new files are not uploaded, since the bucket is public. `scripts/media_manifest.txt` is a local record of what
was uploaded, not in git. Links to publication PDFs are not checked. New publication PDFs:
`scripts/upload_publications_r2.sh <file>`. Every Cloudflare command is logged in `logs/cloudflare/` (not in git).

## Checks

- All 10,404 files compared by checksum over HTTPS. NAS copy made first, same file count and bytes.
- Test build without media: 43 MB, about 22 s. 9,607 of 9,612 media URLs on 236 pages load; the other 5 failed before too.

## Pitfalls

- Media is still in git history. Checking out a commit from before this change and coming back makes git delete the
  local media files. Use a separate worktree or clone for old commits.
- `wrangler r2 object put` merges `//` in keys, but the public URL does not. Two files are stored under a `//` name
  because about 35 posts link to them that way.
- Media paths outside HTML (CSS, JSON) need the include too.

## Storage forecast (2026-12-29)

- R2 holds 5.05 GB of the free 10 GB (decimal GB). Media grew 150 MB per month on average since 2024-06.
- 10 GB is reached around 2029-09, 80% range 2029-03 to 2030-06 (3-month blocks of past growth, resampled).
- At the slower rate of 2026-05 to 2026-12 (41 MB per month) it would be about 2037.
