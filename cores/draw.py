#!/usr/bin/env python3
"""Draw open-source protocol cores by lot, for a test with cores that nobody picked.

    draw.py list                          search GitHub by the fixed rules below, write draws/candidates.json
    draw.py draw --seed TEXT --count N    take the first N that elaborate, in the order that the seed gives

Order of events, so that nobody can steer the result:
  1. The rules in this file are committed.
  2. The RTL and the compiler are frozen, both of them, and their commit is written down in draws/ and committed. So neither can be
     changed to suit the candidates.
  3. `list` runs once. The list and its SHA-256 are committed. It has every repository that the search found, with the reason if a
     rule leaves it out. Nothing is chosen yet.
  4. The seed is one round of a public randomness beacon. Which beacon, the number of the round and its time are written down in
     draws/ and committed before that round exists. So nobody knows the seed at steps 1 to 3.
  5. After that round `draw` runs with its value. The order is the SHA-256 of "seed:repository id", smallest first. Anyone can
     repeat it.
The list and the result both have the SHA-256 of this file ("script"), so a reader can see if the code changed between the two.

Search: every word of WORDS in the name or description of a repository, with the main language LANGUAGE, not a fork, created before
CUTOFF. All results count, not only the first pages. Stars, age and quality do not matter.
Repository rules: a licence of LICENCES as GitHub detects it, at most MAX_KB, not in pool.json (those were picked by hand), and not an
entry to the competition that this chip is made for, as far as its name or description says so (EXCLUDE).
Core rules: the state of the repository is its last commit before CUTOFF. A module counts if its name has a mark of the word that found
the repository, it has ports, and it is no test bench. Names are compared by whole parts, so "ir" is in ir_decoder and not in first or
direct. If one such module uses another, only the outer one counts. A piece of a core (PIECES) does not count. If several are left, the
seed gives the order, and the first one that elaborates in Icarus Verilog is taken. One core for each repository.
Every repository that was reached and every module that was tried is in the log with the reason why it was left out.

What these rules leave out, so the result says nothing about it:
  - Repositories whose main language on GitHub is SystemVerilog or VHDL, or anything else but Verilog.
  - Repositories with no licence that GitHub detects, and those with a licence that is not in LICENCES.
  - Repositories that do not say the protocol in their name or description, and modules that do not say it in their name. A mark at
    the end of a longer part, as in simpleuart, is missed too.
  - Servo, PWM, quadrature encoders, plain LEDs and ultrasonic distance sensors. They are pulses and levels, not communication
    protocols, and they are easy. A good result with them would say little.

The result has the search words of every core that was drawn: "words" found the repository, "fits" are those whose marks are in the
name of the module. "by_word" counts the cores by "fits". The list has the number of repositories for every word. So the result can be
given for each protocol, a total alone hides which ones failed.

Speed, size on the chip, number of clocks and inout ports are no reason to leave a core out. The result says what is known of them.
Nothing that is downloaded is run. Icarus Verilog only elaborates it (-t null).
A core that was drawn still needs a shell, which is written by hand.

GitHub allows 10 searches a minute without a login, so `list` takes a while. GITHUB_TOKEN in the environment makes it faster.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import fetch

HERE = Path(__file__).resolve().parent
DRAWS = HERE / "draws"
API = "https://api.github.com"

# The rules. A change after step 3 of the order above makes the list invalid, `draw` checks that.
LANGUAGE = "Verilog"
CUTOFF = "2026-12-01"
MAX_KB = 20_000                 # size of the repository as GitHub gives it
MAX_SOURCE = 200_000            # bytes of the files that one core needs
LICENCES = [
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0", "Unlicense", "Zlib", "BSL-1.0", "MPL-2.0",
    "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0", "CERN-OHL-P-2.0", "CERN-OHL-W-2.0", "CERN-OHL-S-2.0",
]
# Search word: the marks of its protocol, one of them has to be in the name of a module. See fits() for how they are compared.
WORDS = {
    "uart": ["uart"],
    "rs232": ["rs232", "uart"],
    "rs485": ["rs485", "uart"],
    "spi": ["spi", "spimaster", "spislave"],
    "i2c": ["i2c", "iic"],
    "smbus": ["smbus", "smb", "i2c"],
    "i2s": ["i2s"],
    "spdif": ["spdif"],
    "can bus": ["can", "canfd", "canbus"],
    "lin bus": ["lin", "linbus"],
    "1-wire": ["onewire", "one_wire", "1wire", "owm", "w1", "ds18b20"],
    "onewire": ["onewire", "one_wire", "1wire", "owm", "w1", "ds18b20"],
    "ps2": ["ps2"],
    "usb": ["usb"],
    "10base-t": ["10base", "tenbase", "manch", "ethernet", "eth"],
    "manchester": ["manch"],
    "mdio": ["mdio", "smi"],
    "jtag": ["jtag", "tap"],
    "swd": ["swd"],
    "ws2812": ["ws28", "neopixel"],
    "midi": ["midi"],
    "dmx512": ["dmx"],
    "infrared": ["infrared", "ir", "irda", "nec", "rc5"],
    "hdlc": ["hdlc"],
    "modbus": ["modbus"],
    "dht11": ["dht"],
    "wiegand": ["wiegand"],
    "sent protocol": ["sent"],
}
# Marks that say enough on their own: a part of the name may go on after them, as in uartlite or manchester. No other mark may do that.
SAFE = [
    "uart", "rs232", "rs485", "i2c", "smbus", "spdif", "canbus", "linbus", "onewire", "ds18b20", "usb", "10base", "tenbase", "manch",
    "mdio", "jtag", "swd", "ws28", "neopixel", "infrared", "hdlc", "modbus", "wiegand",
]
# A module with one of these parts in its name is a piece of a core and too easy to count, such as uart_baud_gen.
PIECES = ["baud", "baudrate", "prescaler", "divider", "clkdiv", "crc", "debounce", "debouncer"]
EXCLUDE = ["jane street", "janestreet", "jane-street", "jane_street", "protocol emulator", "protocol-emulator"]
BENCH = re.compile(r"(^|[/_.\-])(tb|tbs|test|tests|testbench|testbenches|bench|sim|simulation|verif|formal)([/_.\-]|$)", re.I)

COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*|\"(?:[^\"\\\n]|\\.)*\"", re.S)
MODULE = re.compile(r"\bmodule\s+(\w+)(.*?)\bendmodule\b", re.S)       # used after COMMENTS are taken out


def rules_hash():
    rules = [LANGUAGE, CUTOFF, MAX_KB, MAX_SOURCE, LICENCES, WORDS, SAFE, PIECES, EXCLUDE, BENCH.pattern]
    return hashlib.sha256(json.dumps(rules).encode()).hexdigest()


def script_hash():
    """Of this file. It is only recorded, a different one is no reason to stop."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


# GitHub

def ask(path, **query):
    url = f"{API}/{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "core-draw"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    for attempt in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as err:
            if err.code not in (403, 429, 500, 502, 503):
                raise
            reset = err.headers.get("x-ratelimit-reset")
            wait = float(reset) - time.time() if err.headers.get("x-ratelimit-remaining") == "0" and reset else 20 * (attempt + 1)
        except (urllib.error.URLError, TimeoutError):
            wait = 20 * (attempt + 1)
        time.sleep(min(max(wait, 1), 3600) + 1)
    raise RuntimeError(f"GitHub does not answer: {path}")


def search(word, first="2008-01-01", last=None):
    """All repositories for one word. GitHub gives at most 1000 results for a search, so a longer one is split by date."""
    last = last or str(datetime.date.fromisoformat(CUTOFF) - datetime.timedelta(days=1))
    text = f'"{word}" in:name,description language:{LANGUAGE} fork:false created:{first}..{last}'
    found, page, partial = [], 1, 0
    while True:
        answer = ask("search/repositories", q=text, per_page=100, page=page)
        if answer["incomplete_results"]:
            partial += 1                # GitHub ran out of time, the same question usually works later
            if partial > 10:
                raise RuntimeError(f"GitHub gives only a part of the results for {word}")
            time.sleep(20)
            continue
        if answer["total_count"] > 1000:
            a, b = (datetime.date.fromisoformat(d) for d in (first, last))
            if a == b:
                raise RuntimeError(f"more than 1000 results for {word} on {first}")
            middle = a + (b - a) // 2
            return search(word, first, str(middle)) + search(word, str(middle + datetime.timedelta(days=1)), last)
        found += answer["items"]
        if not answer["items"] or len(found) >= answer["total_count"]:
            return found
        page += 1


def repository_reason(item, by_hand):
    """Why the rules leave a repository out, or None."""
    licence = (item.get("license") or {}).get("spdx_id")
    text = f"{item['full_name']} {item.get('description') or ''}".lower()
    if item["full_name"].lower() in by_hand:
        return "already in pool.json"
    if any(word in text for word in EXCLUDE):
        return "an entry to the same competition"
    if licence not in LICENCES:
        return f"licence: {licence or 'none'}"
    if item["size"] > MAX_KB:
        return f"size: {item['size']} kB"
    return None


def tally(entries, word):
    """How many repositories a word found, and how many of them may be drawn. A repository can count for several words."""
    mine = [e for e in entries if word in e["words"]]
    return {"found": len(mine), "may_be_drawn": sum(e["left_out"] is None for e in mine)}


def make_list():
    path = DRAWS / "candidates.json"
    if path.exists():
        sys.exit(f"{path.name} is there already. It is made once.")
    by_hand = {"/".join(c["repository"].rstrip("/").split("/")[-2:]).lower() for c in fetch.load_pool()}
    found = {}
    for word in WORDS:
        items = search(word)
        print(f"{word:14} {len(items)} repositories", flush=True)
        for item in items:
            entry = found.setdefault(item["id"], {
                "id": item["id"], "repository": item["html_url"], "words": [], "licence": (item.get("license") or {}).get("spdx_id"),
                "size_kb": item["size"], "left_out": repository_reason(item, by_hand)})
            entry["words"].append(word)
    out = {"about": "Made by draw.py list, before the seed was known.", "date": str(datetime.date.today()), "rules": rules_hash(),
           "script": script_hash(),
           "words": {word: tally(found.values(), word) for word in WORDS}, "repositories": sorted(found.values(), key=lambda e: e["id"])}
    DRAWS.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    good = sum(e["left_out"] is None for e in out["repositories"])
    print(f"{len(found)} repositories, {good} may be drawn")
    print(f"SHA-256 {hashlib.sha256(path.read_bytes()).hexdigest()}")


# the draw

def order(seed, items, key):
    """The lot: sorted by SHA-256 of "seed:key"."""
    return sorted(items, key=lambda item: hashlib.sha256(f"{seed}:{key(item)}".encode()).hexdigest())


def readings(name):
    """The parts of a module name in small letters. It is cut at every character that is no letter, at digits and at changes of case.

    A run of capitals can end in two ways: SPIMaster is SPI + Master, SPIslave is SPI + slave. So there are two readings.
    """
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name)
    cuts = (r"(?<=[A-Z])(?=[A-Z][a-z])", r"(?<=[A-Z][A-Z])(?=[a-z])")
    return [[part.lower() for part in re.findall(r"[A-Za-z]+|\d+", re.sub(cut, "_", name))] for cut in cuts]


def fits(name, marks):
    """True if one of the marks is in the name: as a whole part, or as whole parts in a row (i2s is i + 2 + s).

    A mark of SAFE only has to begin a part. It does not count in the middle of one: quartus, passwd and statusbit have no protocol.
    """
    small = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", name).lower()
    for mark in marks:
        before = r"(?<!\d)" if mark[0].isdigit() else r"(?<![a-z])"
        if mark in SAFE and re.search(before + re.escape(mark), small):
            return True
        want = re.findall(r"[a-z]+|\d+", mark)
        if any(parts[n:n + len(want)] == want for parts in readings(name) for n in range(len(parts))):
            return True
    return False


def modules_of(root, files):
    """{module name: [(file, text of the module without comments and strings), ...]}"""
    found = {}
    for name in files:
        text = COMMENTS.sub(" ", (root / name).read_text(encoding="utf-8", errors="replace"))
        for match in MODULE.finditer(text):
            found.setdefault(match[1], []).append((name, match[0]))
    return found


def uses(text, names):
    """The modules of `names` that are instantiated in the text of a module."""
    words = set(re.findall(r"^[ \t]*(?:\w+\s*:\s*)?(\w+)\s*(?:#\s*\(|\w+\s*(?:\[[^\]]*\]\s*)?\()", text, re.M))
    return (words | set(re.findall(r"\bbegin(?:\s*:\s*\w+)?\s+(\w+)\s+(?:#\s*\(|\w+\s*\()", text))) & names


def has_ports(text):
    head = text[:text.index(";")] if ";" in text else text
    return bool(re.search(r"\b(input|output|inout)\b", text)) and "(" in head


def closure(name, modules, near):
    """The files that a core needs, or the reason why that is not clear."""
    todo, files, seen = [(name, near)], [], set()
    while todo:
        module, folder = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        places = sorted({f for f, _ in modules[module]})
        if len(places) > 1:
            same = [f for f in places if str(Path(f).parent) == folder]
            if len(same) != 1:
                return None, f"module {module} is in {len(places)} files"
            places = same
        if places[0] not in files:
            files.append(places[0])
        text = next(t for f, t in modules[module] if f == places[0])
        todo += [(m, str(Path(places[0]).parent)) for m in sorted(uses(text, set(modules)) - {module})]
    return files, None


def icarus_version():
    return subprocess.run(["iverilog", "-V"], capture_output=True, text=True, check=True).stdout.splitlines()[0]


def elaborate(root, files, folders, top):
    """None if Icarus Verilog accepts the module, else its first error."""
    command = ["iverilog", "-g2012", "-t", "null", "-s", top, *(f"-I{root / d}" for d in folders), *(str(root / f) for f in files)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, cwd=root)
    except subprocess.TimeoutExpired:
        return "takes more than 60 s"
    if done.returncode == 0:
        return None
    lines = (done.stdout + done.stderr).replace(str(root) + "/", "").splitlines()
    return next((ln for ln in lines if "error" in ln.lower() or "unknown module" in ln.lower()), lines[0] if lines else "failed")[:200]


def draw_from(seed, entry, log):
    """Try one repository. Returns a pool entry, or None and logs the reason."""
    owner_name = "/".join(entry["repository"].split("/")[-2:])
    commits = ask(f"repos/{owner_name}/commits", until=f"{CUTOFF}T00:00:00Z", per_page=1)
    if not commits:
        return log("no commit before the cutoff")
    core = {"repository": entry["repository"], "commit": commits[0]["sha"]}
    fetch.fetch(core)
    root = fetch.repo_dir(core)
    tracked = fetch.git(root, "ls-files", "-s").splitlines()
    paths = [line.split("\t", 1)[1] for line in tracked if line.startswith("100")]      # plain files, no links or submodules
    licence_files = [p for p in paths if "/" not in p and re.match(r"(licen[cs]e|copying|unlicense)", p, re.I)]
    if not licence_files:
        return log("no licence file at that commit")
    sources = [p for p in paths if p.endswith((".v", ".sv")) and not BENCH.search(p)]
    folders = sorted({str(Path(p).parent) for p in paths if p.endswith((".vh", ".svh", ".h", ".v"))})
    modules = modules_of(root, sources)
    marks = sorted({mark for word in entry["words"] for mark in WORDS[word]})
    fitting = {}
    for name, places in modules.items():
        for path, text in places:
            if fits(name, marks) and has_ports(text) and not BENCH.search(name) \
                    and not re.search(r"\$(finish|stop|dumpfile)\b", text):
                fitting[name] = path
    inner = {used for name in fitting for _, text in modules[name] for used in uses(text, set(fitting)) if used != name}
    outer = order(seed, sorted(set(fitting) - inner), lambda name: f"{entry['id']}:{name}")
    if not outer:
        return log(f"no module of a protocol among {len(modules)}")
    for name in outer:
        if fits(name, PIECES):
            log(f"module {name}: a piece of a core, by its name")
            continue
        files, reason = closure(name, modules, str(Path(fitting[name]).parent))
        if files and sum((root / f).stat().st_size for f in files) > MAX_SOURCE:
            reason = f"more than {MAX_SOURCE} bytes of source"
        reason = reason or elaborate(root, files, folders, name)
        if reason:
            log(f"module {name}: {reason}")
            continue
        core.update(licence=entry["licence"], licence_file=licence_files[0], sources=files)
        fetch.check(core)
        text = " ".join(t for f in files for n in modules for p, t in modules[n] if p == f)
        own = next(t for p, t in modules[name] if p == fitting[name])
        return {
            "name": f"{name}_{owner_name.split('/')[0]}".lower().replace("-", "_"), "words": entry["words"],
            "fits": [word for word in entry["words"] if fits(name, WORDS[word])], **core,
            "include_dirs": folders, "top": name, "parameters": {}, "shell": None,
            "inout": bool(re.search(r"\binout\b", own)),
            "clock_edges": sorted(set(re.findall(r"\b(?:pos|neg)edge\s+\w+", text))),
            "notes": "Drawn by lot. The licence is what GitHub detects, it still has to be read.", "status": "elaborates in Icarus Verilog",
        }
    return log("no module is left")


def make_draw(seed, count):
    path = DRAWS / "candidates.json"
    if not path.exists():
        sys.exit("There is no list yet, run draw.py list first.")
    listed = json.loads(path.read_text(encoding="utf-8"))
    if listed["rules"] != rules_hash():
        sys.exit("The rules have changed since the list was made.")
    result = {"seed": seed, "count": count, "list_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "rules": rules_hash(),
              "script": script_hash(), "icarus": icarus_version(), "cores": [], "rejected": []}
    out = DRAWS / f"draw_{hashlib.sha256(seed.encode()).hexdigest()[:12]}.json"
    if out.exists():
        sys.exit(f"{out.name} is there already. A seed is drawn once.")
    entries = order(seed, [e for e in listed["repositories"] if e["left_out"] is None], lambda e: e["id"])
    for place, entry in enumerate(entries, 1):
        if len(result["cores"]) == count:
            break

        def log(reason):
            result["rejected"].append({"place": place, "repository": entry["repository"], "words": entry["words"], "reason": reason})
            print(f"{place:4} out   {entry['repository']}: {reason}", flush=True)

        try:
            core = draw_from(seed, entry, log)
        except (fetch.FetchError, urllib.error.HTTPError, OSError) as err:
            core = log(f"could not be read: {type(err).__name__} {err}"[:200])
        if core:
            result["cores"].append({"place": place, **core})
            print(f"{place:4} TAKEN {entry['repository']}: {core['top']}", flush=True)
    result["by_word"] = {word: sum(word in core["fits"] for core in result["cores"]) for word in WORDS}
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"{len(result['cores'])} of {count} cores drawn, {len(result['rejected'])} lines of rejections, in {out.name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("list", help="search and write the list of candidates, once")
    draw = sub.add_parser("draw", help="draw cores from the list")
    draw.add_argument("--seed", required=True, help="the value of the beacon round, as it is published")
    draw.add_argument("--count", required=True, type=int)
    opts = ap.parse_args()
    if opts.what == "list":
        make_list()
    else:
        make_draw(opts.seed, opts.count)


if __name__ == "__main__":
    main()
