"""Check GitHub for a newer version and install it on request.

A git clone is fast-forwarded with git. An unzipped copy (no git needed) downloads
the public repository as a zip and writes it over the program files. Updating runs whatever was pushed to the repository, so it only ever happens
when someone presses the button.
"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

import requests

from . import __version__
from .config import ROOT

CHECK_EVERY = 60  # seconds
KEEP = {"config.json", "profile", "logs", ".venv", ".git"}  # never written by an update


def source_repo(root=ROOT):
    """'owner/name', written into the zip by package.py."""
    try:
        repo = json.loads((root / "mstool" / "source.json").read_text(encoding="utf-8"))["repo"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return repo if re.fullmatch(r"[\w.-]+/[\w.-]+", str(repo)) else ""


def installed_commit(root=ROOT):
    """GitHub zips and 'git archive' fill this in (see .gitattributes)."""
    try:
        text = (root / "mstool" / "commit.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return text if re.fullmatch(r"[0-9a-f]{40}", text) else ""


def latest_commit(repo):
    """Ask the way 'git ls-remote' does. GitHub's REST API allows only 60
    anonymous requests an hour, too few for checking every minute."""
    r = requests.get(f"https://github.com/{repo}.git/info/refs", params={"service": "git-upload-pack"},
                     headers={"User-Agent": "MStool"}, timeout=20)
    if r.status_code in (401, 404):
        raise RuntimeError("repository not found (it has to be public)")
    r.raise_for_status()
    found = re.search(rb"([0-9a-f]{40}) HEAD\x00", r.content)
    if not found:
        raise RuntimeError("unexpected answer from GitHub")
    return found.group(1).decode()


def download(repo, sha):
    r = requests.get(f"https://github.com/{repo}/archive/{sha}.zip", timeout=120)
    r.raise_for_status()
    return r.content


def unpack(data, root, sha):
    """Write a GitHub zip (one top folder) over root, leaving personal files alone."""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(io.BytesIO(data)) as z:
        files = []
        for info in z.infolist():
            parts = PurePosixPath(info.filename).parts[1:]
            if info.is_dir() or not parts or parts[0] in KEEP:
                continue
            if any(p == ".." or "\\" in p or ":" in p for p in parts):
                raise ValueError("The download looks wrong, so nothing was updated.")
            staged = Path(tmp, *parts)
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(z.read(info))
            files.append(parts)
        if ("mstool", "__init__.py") not in files:
            raise ValueError("The download is not MStool, so nothing was updated.")
        for parts in files:
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(tmp, *parts).read_bytes())
            if target.suffix == ".sh":
                target.chmod(0o755)
    (root / "mstool" / "commit.txt").write_text(sha + "\n", encoding="utf-8")


def check_zip(root=ROOT):
    result = {"state": "unknown", "behind": 0, "note": ""}
    repo, have = source_repo(root), installed_commit(root)
    if not repo or not have:
        result["note"] = "This copy was not made with package.py, so updates cannot be checked."
        return result
    try:
        latest = latest_commit(repo)
    except (requests.RequestException, RuntimeError, ValueError, KeyError) as e:
        result["note"] = f"Could not check: {e}"
        return result
    result["state"] = "current" if latest == have else "available"
    return result


def git(root, *args):
    # Never stop to ask for a password: fail instead.
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    done = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True,
                          text=True, errors="replace", timeout=60)
    if done.returncode:
        lines = (done.stderr or done.stdout).strip().splitlines()
        raise RuntimeError(lines[0] if lines else f"git {args[0]} failed")
    return done.stdout.strip()


def current_commit(root=ROOT):
    try:
        # A zip download inside some other checkout must not report that one.
        if not (root / ".git").exists():
            return installed_commit(root)[:7]
        return git(root, "rev-parse", "--short", "HEAD")
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return ""


def check(root=ROOT):
    """Return {'state': current|available|unknown, 'behind': n, 'note': text}."""
    if not (root / ".git").exists():
        return check_zip(root)
    result = {"state": "unknown", "behind": 0, "note": ""}
    try:
        if not git(root, "remote"):
            result["note"] = "No GitHub repository connected yet."
            return result
        git(root, "fetch", "--quiet")
        ahead, behind = map(int, git(root, "rev-list", "--left-right", "--count", "HEAD...@{upstream}").split())
    except FileNotFoundError:
        result["note"] = "Git is not installed."
        return result
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        result["note"] = f"Could not check: {e}"
        return result
    result.update(state="available" if behind else "current", behind=behind)
    if ahead:
        result["note"] = f"This copy has {ahead} commit(s) that are not on GitHub."
    return result


def apply(root=ROOT):
    """Install GitHub's version. Raises ValueError if that is not possible."""
    status = check(root)
    if status["state"] != "available":
        raise ValueError(status["note"] or "Already up to date.")
    requirements = root / "requirements.txt"
    before = requirements.read_bytes() if requirements.exists() else b""
    if (root / ".git").exists():
        if git(root, "status", "--porcelain", "--untracked-files=no"):
            raise ValueError("Files in this folder were edited by hand, so nothing was updated.")
        try:
            git(root, "merge", "--ff-only", "--quiet", "@{upstream}")
        except RuntimeError as e:
            raise ValueError(f"Could not update: {e}")
    else:
        repo = source_repo(root)
        try:
            sha = latest_commit(repo)
            unpack(download(repo, sha), root, sha)
        except (requests.RequestException, RuntimeError, OSError, zipfile.BadZipFile) as e:
            raise ValueError(f"Could not update: {e}")
    if requirements.exists() and requirements.read_bytes() != before:
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(requirements)], check=True)
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
        except subprocess.CalledProcessError:
            (root / ".venv" / ".ready").unlink(missing_ok=True)  # the launcher retries next start
            raise ValueError("Code updated, but installing libraries failed. Close MStool and start it again.")


def version():
    return {"version": __version__, "commit": current_commit()}
