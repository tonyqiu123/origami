#!/usr/bin/env python3
"""Fetch the open-source cores named in pool.json into cores/build/.

    fetch.py                 fetch every repository and check it
    fetch.py NAME ...        only the repositories of these cores
    fetch.py --check         no network: check what is already there
    fetch.py --list          one line for each core
    fetch.py --files NAME    print the files to compile (shell first), and any -I flags

Nothing fetched is ever run. Submodules, hooks and filters are off.
What is checked: the commit is the pinned one (git checks the content against that hash when it fetches),
and every file we use, as it lies on disk, has the blob hash which that commit records.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
PAD = HERE.parent / "origami" / "pad.v"      # for the shell of a core with inout ports, see its header
ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_TERMINAL_PROMPT": "0",
}


class FetchError(Exception):
    pass


def load_pool():
    with open(HERE / "pool.json", encoding="utf-8") as f:
        return json.load(f)["cores"]


def load_own():
    """Our own cores, own.json. Nothing to fetch. The pool, and every number about it, is without them."""
    with open(HERE / "own.json", encoding="utf-8") as f:
        return json.load(f)["cores"]


def load_holdout():
    """The cores that draw.py drew by lot, with their shells, in the format of pool.json. The file comes after the draw. They are not part of the pool."""
    path = HERE / "holdout.json"
    return json.loads(path.read_text(encoding="utf-8"))["cores"] if path.exists() else []


def load_all():
    return load_pool() + load_own() + load_holdout()


def repo_dir(core):
    owner, repo = core["repository"].rstrip("/").split("/")[-2:]
    return BUILD / f"{owner}__{repo}__{core['commit'][:12]}"


def git(where, *args):
    cmd = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.autocrlf=false", "-C", str(where), *args]
    done = subprocess.run(cmd, env=ENV, capture_output=True, text=True)
    if done.returncode:
        raise FetchError(f"git {args[0]} failed: {done.stderr.strip()}")
    return done.stdout.strip()


def fetch(core):
    """Get the pinned commit, and only that commit."""
    if core.get("ours"):
        return
    where = repo_dir(core)
    if not (where / ".git").is_dir():
        where.mkdir(parents=True, exist_ok=True)
        git(where, "init", "-q")
    try:
        if git(where, "rev-parse", "-q", "--verify", "HEAD^{commit}") == core["commit"]:
            return
    except FetchError:
        pass
    git(where, "fetch", "-q", "--depth", "1", "--no-tags", "--no-recurse-submodules",
        core["repository"], core["commit"])
    git(where, "checkout", "-q", "--detach", core["commit"])


def used_files(core):
    return [core["licence_file"], *core["sources"], *core.get("includes", []), *core.get("data", [])]


def work_dir(core):
    """Where to start a tool. A core that reads a file while it is compiled or simulated gives its path from the repository."""
    return repo_dir(core) if core.get("data") else None


def blob_hash(path):
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def check(core):
    if core.get("ours"):
        return
    where = repo_dir(core)
    if not (where / ".git").is_dir():
        raise FetchError("not fetched yet")
    head = git(where, "rev-parse", "HEAD")
    if head != core["commit"]:
        raise FetchError(f"HEAD is {head}, pool.json pins {core['commit']}")
    for name in used_files(core):
        path = where / name
        if not path.is_file() or path.is_symlink():
            raise FetchError(f"{name} is missing or is a link")
        want = git(where, "rev-parse", f"HEAD:{name}")
        got = blob_hash(path)
        if got != want:
            raise FetchError(f"{name} has hash {got}, the commit has {want}")


def uses_pad(core):
    """Whether the shell joins an inout port of the core to a pin, by an origami_pad."""
    if not core.get("shell"):
        return False
    text = (HERE / core["shell"]).read_text(encoding="utf-8")
    return re.search(r"\borigami_pad\b", re.sub(r"/\*.*?\*/|//[^\n]*", " ", text, flags=re.S)) is not None


def compile_args(core):
    """Arguments for iverilog or Yosys read_verilog: the include folders, the shell, the sources, and pad.v if the shell needs it."""
    where = None if core.get("ours") else repo_dir(core)
    args = [f"-I{where / d}" for d in core.get("include_dirs", [])]
    if core.get("shell"):
        args.append(str(HERE / core["shell"]))
    return args + [str(where / s) for s in core["sources"]] + [str(PAD)] * uses_pad(core)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", metavar="NAME")
    ap.add_argument("--check", action="store_true", help="no network, only check")
    ap.add_argument("--list", action="store_true", help="list the pool")
    ap.add_argument("--files", action="store_true", help="print the compile arguments of the cores")
    opts = ap.parse_args()

    pool = load_all()
    known = {c["name"] for c in pool}
    # NAME_FAST0 and the like is a variant of our core NAME, see programs/build.py
    variants = {"_".join([c["name"], *(f"{k}{v}" for k, v in p.items())]): c["name"] for c in pool for p in c.get("variants", [])}
    opts.names = [variants.get(n, n) for n in opts.names]
    for name in opts.names:
        if name not in known:
            ap.error(f"no core named {name} in pool.json, own.json or holdout.json")
    cores = [c for c in pool if not opts.names or c["name"] in opts.names]

    if opts.list:
        for c in cores:
            print(f"{c['name']:32} {c['protocol']:14} {c['role']:28} {c['licence']}")
        return 0
    if opts.files:
        for c in cores:
            print("\n".join(compile_args(c)))
        return 0

    bad = 0
    for c in cores:
        try:
            if not opts.check:
                fetch(c)
            check(c)
            print(f"ok    {c['name']}")
        except FetchError as err:
            bad += 1
            print(f"FAIL  {c['name']}: {err}")
    print(f"{len(cores) - bad} of {len(cores)} cores fetched and checked")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
