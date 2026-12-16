#!/usr/bin/env python3
"""Build the zip to hand to someone. It can update itself from your GitHub repository.

Run after committing and pushing:  python3 package.py
"""
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def git(*args):
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        sys.exit(done.stderr.strip() or f"git {args[0]} failed")
    return done.stdout.strip()


def main():
    url = git("remote", "get-url", "origin")
    found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    if not found:
        sys.exit(f"'origin' is not a GitHub repository: {url}")
    if git("status", "--porcelain", "--untracked-files=no"):
        sys.exit("Commit (and push) your changes first; the zip is built from the last commit.")
    out = ROOT / "dist" / "MStool.zip"
    out.parent.mkdir(exist_ok=True)
    git("archive", "--format=zip", "--prefix=MStool/", "-o", str(out), "HEAD")
    with zipfile.ZipFile(out, "a") as z:
        z.writestr("MStool/mstool/source.json", json.dumps({"repo": found.group(1)}) + "\n")
    print(f"Built {out}\nUpdates come from github.com/{found.group(1)} (must be public).")


if __name__ == "__main__":
    main()
