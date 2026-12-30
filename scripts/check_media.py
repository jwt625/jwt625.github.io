"""Git hook checks for images and documents linked in new lines.

pre-commit: linked files must exist, with the exact upper/lower case. No network.
pre-push:   same check on the pushed commits, then upload new files to R2.

Only linked files are uploaded. The bucket is public, so unlinked files are left alone.
"""
import os
import re
import subprocess
import sys
import unicodedata
from urllib.parse import unquote

MANIFEST = "scripts/media_manifest.txt"
SOURCES = ["*.md", "*.html", "*.yml", "*.css", "*.js", "data/*.json"]
SKIP = [":(exclude)docs", ":(exclude)DevLog", ":(exclude)scripts", ":(exclude)_posts/scraping", ":(exclude)README.md"]
LINK = re.compile(r"(?<![\w.])/assets/(?:images|doc)/")


def nfc(text):
    return unicodedata.normalize("NFC", text)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def pushed_ranges():
    """Yield diff arguments for each pushed branch, from the lines git gives a pre-push hook."""
    for line in sys.stdin:
        _, local, _, remote = line.split()
        if set(local) == {"0"}:  # branch deletion
            continue
        known = subprocess.run(["git", "cat-file", "-e", remote], capture_output=True, check=False)
        if set(remote) == {"0"} or known.returncode:
            remote = git("merge-base", "origin/master", local).strip()
        yield [remote, local]


def new_links(what):
    """Yield (source file, character before the link, rest of the line) for each added link."""
    diff = git("-c", "core.quotepath=off", "diff", *what, "-U0", "--no-color",
               "--diff-filter=ACMR", "--", *SOURCES, *SKIP)
    source = ""
    for line in diff.split("\n"):
        if line.startswith("+++ "):
            source = line[6:]
        elif line.startswith("+"):
            text = re.sub(r"<!--.*?-->", "", line[1:])
            text = text.replace("https://outside5sigma.com/assets/", "/assets/")
            for match in LINK.finditer(text):
                before = text[match.start() - 1] if match.start() else ""
                yield source, before, text[match.start() + 1:]


def candidates(before, rest):
    """Possible paths, longest first, since names may contain spaces or parentheses."""
    if before in ('"', "'"):
        return [rest.split(before)[0]]
    if before == "(":
        ends = [m.start() for m in re.finditer(r"\)", rest)]
        return [rest[:end] for end in reversed(ends)] or [rest.strip()]
    return [re.split(r"[\s\"'<>]", rest)[0]]


def main():
    push = sys.argv[1:] == ["pre-push"]
    os.chdir(git("rev-parse", "--show-toplevel").strip())
    on_disk = {}
    for root in ("assets/images", "assets/doc"):
        for folder, _, names in os.walk(root):
            for name in names:
                path = os.path.join(folder, name)
                on_disk[nfc(path)] = path
    lower = {path.lower(): path for path in on_disk}
    uploaded = {}
    if os.path.exists(MANIFEST):
        with open(MANIFEST, encoding="utf-8") as f:
            uploaded = {p: int(n) for n, p in (line.rstrip("\n").split("\t", 1) for line in f)}

    upload, problems = {}, []
    ranges = list(pushed_ranges()) if push else [["--cached"]]
    for source, before, rest in (link for what in ranges for link in new_links(what)):
        paths = [nfc(unquote(re.sub(r"[?#].*$", "", c))) for c in candidates(before, rest)]
        path = next((p for p in paths if p in on_disk or p in uploaded), paths[-1])
        if path.endswith("/"):  # empty cover placeholder
            continue
        if path in on_disk:
            if uploaded.get(path) != os.path.getsize(on_disk[path]):
                upload[path] = source
        elif path not in uploaded:
            fixed = re.sub("/+", "/", path)
            hint = lower.get(fixed.lower())
            problems.append(f"  {source}: {path}" + (f"\n    did you mean {hint}" if hint else ""))

    if problems:
        print(f"{'Push' if push else 'Commit'} stopped: these linked files do not exist (names are case sensitive online):")
        print("\n".join(dict.fromkeys(problems)))
        return 1
    if not push or not upload:
        return 0
    print(f"Uploading {len(upload)} linked media files to R2 before the push")
    if subprocess.run(["scripts/upload_media_r2.sh", *sorted(upload)], check=False).returncode:
        print("Push stopped: upload failed. If the login expired: pnpm dlx wrangler login")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
