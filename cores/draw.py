#!/usr/bin/env python3
"""Draw five open-source cores by lot, for a test with protocols that we have never tried and cores that we have never opened.

    draw.py list      search GitHub by the fixed rules below, write draws/candidates.json with the round of the seed
    draw.py draw      after that round: draw COUNT cores, each of another protocol, write draws/drawn.json

The chip and its compiler were made while we looked at the cores in pool.json. So those say little about a core that comes later.
This test does. The rules were written down before any of us opened a core of these protocols, so nobody knew what fits.
What we had seen: when pool.json was made, on 2026-12-24, one search on GitHub also had the words midi, lin bus, dmx512, sent protocol, hdlc,
wiegand, dht11, rc5, dshot and modbus. It showed the ten repositories with the most stars for each, 54 lines in all, with the name, the licence
and the first 70 letters of the description. One of them was opened, a UART for the link of a pocket calculator. It is in OPENED. Under the other
words of that search a few more names came up that belong here, such as four for IRIG-B. None of those was opened.

Order of events, so that nobody can steer the result:
  1. The rules in this file are committed.
  2. The RTL, the compiler and the ladder of compile steps (programs/sweep.py NAME --ladder) are frozen, and their commit is written down in
     draws/ and committed. None of them changes to suit a core.
  3. `list` runs once, and the list is committed. It has every repository that the search found, with the reason if a rule leaves it out.
     Nothing is chosen yet. The list also names the round of the public random beacon drand that will be the seed: the first one that
     comes LEAD seconds after the list was made. Until then nobody can know its value, and nobody chooses it.
  4. After that round `draw` runs once. It asks the beacon for the value and takes no seed from us. Anyone can repeat it.
Both files have the SHA-256 of this file ("script"), so a reader can see if the code changed between the two.

The lot: the SHA-256 of "seed:name of the protocol" gives the order of the protocols, smallest first. In a protocol the SHA-256 of
"seed:repository id" gives the order of its repositories, and the first one that has a core by the rules below is taken. Then the next
protocol follows, until there are COUNT cores of COUNT protocols. If a protocol has no such core, the next one moves up and the log says so.

Protocols (PROTOCOLS): serial ones, with a normal speed of at most 10 Mbit/s. That is the speed of 10BASE-T, the fastest protocol that we had in mind
for this chip, and one that it does not reach. Left out is
  - what is in pool.json or own.json, or has a checker or a model in checkers/: UART, SPI, I2C, I2S, S/PDIF, CAN, 1-Wire, PS/2, USB, JTAG, SWD,
    WS2812, MDIO, infrared NEC, differential Manchester, TM1637, 10BASE-T, servo pulses and quadrature,
  - what is almost the same on the wire as one of these: RS232 and RS485 (UART), plain Manchester (10BASE-T), SMBus and SCCB (I2C), TM1638
    (TM1637), SK6812 (WS2812), and the many chips with SPI under another name, such as Microwire, MAX7219, APA102, DS1302 and SD cards in SPI mode,
  - what is normally faster: I3C, SD cards with their own bus, AC'97, ADAT, SoundWire, RFFE, SPMI, full-speed USB and all video,
  - parallel buses and displays.
The list is from general knowledge, nobody searched for cores to make it longer or shorter. A protocol that is missing was forgotten.

Not all of these protocols are far from the ones that we tried. "like" says which are close, and a result has to say it too:
  - UART: LIN, DMX512, MIDI, Modbus RTU, KNX, Profibus, ISO 7816, IrDA SIR and UPDI send bytes with a start bit and a stop bit, as a UART
    does. What is new in them is what lies around the bytes: breaks, gaps, parity, check sums, short pulses.
  - Manchester: RC-5, DALI, MIL-STD-1553 and EM4100 have the line code of 10BASE-T, at another speed and with other frames.
  - SPI: SSI encoders and the controllers of NES and SNES are shift registers with a clock.

Search: every word of a protocol in the name or description of a repository, with the main language LANGUAGE, not a fork, created before
CUTOFF. All results count, not only the first pages. Stars, age and quality do not matter.
Repository rules: a licence of LICENCES as GitHub detects it, at most MAX_KB, not in pool.json and not in OPENED, which are the others that one of us
has opened. We also looked through the entries to the competition that this chip is made for, all of them created after 2026-09-08. CUTOFF is
before that day, so none of them can be drawn.
Core rules: the state of the repository is its last commit before CUTOFF. A module counts if its name has a mark of the protocol, it has
ports, and it is no test bench. Names are compared by whole parts, so "lin" is in lin_master and not in line or inline. If one such module
uses another, only the outer one counts. A piece of a core (PIECES) does not count. If several are left, the seed gives the order, and the
first one that elaborates in Icarus Verilog is taken. One core for each repository.
Every repository that was reached and every module that was tried is in the log with the reason why it was left out.
Speed, size on the chip, number of clocks and inout ports are never a reason to leave a core out. They are a result.

What happens with the five cores, also fixed now:
  1. The shell and the bench of all five are written and committed before anyone gives one of them to the compiler of the chip. For the shell the
     ports, parameters and documentation of the core are read. The bench is written from the standard, or from the best public description
     if the standard is not public, and never from the core. It names what it was written from. It has to reject at least one planted wrong core.
     What starts a pass of the chip belongs to the shell and is committed with it: the fields virtual_clock_hz (see 2), same_pass, ticks, tick_edges,
     lock_on and clock_pin of the core's entry, SPEC.md section 5. They follow from the standard and from the interface of the core, never from a try:
     ticks, tick_edges and clock_pin if the other side makes the clock, lock_on if the clock has to be found in the edges of a line, and same_pass if
     the core answers a clock made by somebody else, or makes a clock on its pins and reads the answer only one virtual clock after the edge.
  2. The bench runs at the speed that PROTOCOLS has. The virtual clock is the lowest one that the documentation or the parameters of the core
     allow for that speed. If they give no limit, it is the lowest with which the core passes its bench in an ordinary simulator.
  3. Each core is compiled with the frozen ladder, the same steps for all with nothing chosen for one core, and proved, and its bench runs on the
     RTL of the chip. One attempt.
  4. If the shell or the bench turns out to be wrong it may be corrected, only from the standard or the documentation. The README says what
     was corrected and when. The core, the RTL, the compiler and the ladder stay as they are.
  5. All five results are published in the README, with one of RESULTS for each. If a core fails its bench, the result says if it also fails in an
     ordinary simulator: then the core is wrong, and the chip runs it as it is.

What these rules leave out, so the result says nothing about it:
  - Repositories whose main language on GitHub is SystemVerilog or VHDL, or anything else but Verilog.
  - Repositories with no licence that GitHub detects, and those with a licence that is not in LICENCES.
  - Repositories that do not say the protocol in their name or description, and modules that do not say it in their name.
  - Cores that Icarus Verilog does not elaborate, for example because they need the primitives of one vendor. The log counts them.

Nothing that is downloaded is run. Icarus Verilog only elaborates it (-t null).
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
COUNT = 5
LANGUAGE = "Verilog"
CUTOFF = "2026-09-01"
MAX_KB = 20_000                 # size of the repository as GitHub gives it
MAX_SOURCE = 200_000            # bytes of the files that one core needs
LICENCES = [
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "CC0-1.0", "Unlicense", "Zlib", "BSL-1.0", "MPL-2.0",
    "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0", "CERN-OHL-P-2.0", "CERN-OHL-W-2.0", "CERN-OHL-S-2.0",
]
# The beacon: the default chain of drand, api.drand.sh. Round n comes at GENESIS + (n - 1) * PERIOD in seconds since 1970.
CHAIN = "8990e7a9aaed2ffed73dbd7092123d6f289930540d7651336225dc172e51b2ce"
GENESIS, PERIOD = 1595431050, 30
LEAD = 2 * 3600

# words: what is searched on GitHub. marks: one of them has to be in the name of a module, fits() says how they are compared. A name is cut where
# small letters turn into capitals, so FlexRay needs the mark flex_ray too.
# speed: at which the bench runs, the normal one of the protocol. like: the protocol that we tried and that is close to it on the wire.
PROTOCOLS = {
    "LIN": {"words": ["lin bus", "lin controller", "lin master", "lin slave", "lin protocol"], "marks": ["lin", "linbus"], "speed": "19.2 kbit/s", "like": "UART"},
    "DMX512": {"words": ["dmx512", "dmx"], "marks": ["dmx"], "speed": "250 kbit/s", "like": "UART"},
    "MIDI": {"words": ["midi"], "marks": ["midi"], "speed": "31.25 kbit/s", "like": "UART"},
    "Modbus RTU": {"words": ["modbus"], "marks": ["modbus", "mod_bus"], "speed": "19.2 kbit/s", "like": "UART"},
    "KNX": {"words": ["knx"], "marks": ["knx"], "speed": "9.6 kbit/s", "like": "UART"},
    "Profibus": {"words": ["profibus"], "marks": ["profibus", "profi_bus"], "speed": "1.5 Mbit/s", "like": "UART"},
    "ISO 7816 smart card": {"words": ["iso7816", "iso 7816", "smart card", "smartcard"], "marks": ["iso7816", "smartcard", "smart_card"], "speed": "9.6 kbit/s", "like": "UART"},
    "IrDA SIR": {"words": ["irda"], "marks": ["irda", "ir_da", "sir"], "speed": "115.2 kbit/s", "like": "UART"},
    "UPDI": {"words": ["updi"], "marks": ["updi"], "speed": "115.2 kbit/s", "like": "UART"},
    "RC-5": {"words": ["rc5 infrared", "rc5 ir", "rc5 remote", "rc-5 remote", "philips rc5"], "marks": ["rc5"], "speed": "1.778 ms for a bit", "like": "Manchester"},
    "DALI": {"words": ["dali"], "marks": ["dali"], "speed": "1.2 kbit/s", "like": "Manchester"},
    "MIL-STD-1553": {"words": ["1553", "1553b", "mil-std-1553"], "marks": ["1553", "mil1553", "mil_std_1553"], "speed": "1 Mbit/s", "like": "Manchester"},
    "EM4100": {"words": ["em4100", "em4001", "em4102"], "marks": ["em4100", "em4001", "em4102"], "speed": "125 kHz, 64 periods for a bit", "like": "Manchester"},
    "SSI encoder": {"words": ["ssi encoder", "ssi interface", "ssi master", "ssi slave"], "marks": ["ssi"], "speed": "1 MHz clock", "like": "SPI"},
    "NES and SNES controller": {"words": ["nes controller", "snes controller", "nes gamepad", "snes gamepad"],
                                "marks": ["nes_controller", "snes_controller", "nes_gamepad", "snes_gamepad", "nes_pad", "snes_pad", "nes_joypad", "snes_joypad"],
                                "speed": "12 us for a bit", "like": "SPI"},
    "HDLC": {"words": ["hdlc"], "marks": ["hdlc"], "speed": "64 kbit/s", "like": None},
    "E1 and T1": {"words": ["e1 framer", "t1 framer", "e1 transceiver", "t1 transceiver", "g.703", "g.704"], "marks": ["e1", "t1", "g703", "g704"], "speed": "2.048 Mbit/s for E1, 1.544 Mbit/s for T1", "like": None},
    "ARINC 429": {"words": ["arinc", "arinc429", "arinc 429"], "marks": ["arinc", "arinc429", "a429"], "speed": "100 kbit/s", "like": None},
    "SpaceWire": {"words": ["spacewire"], "marks": ["spacewire", "space_wire", "spw"], "speed": "10 Mbit/s", "like": None},
    "FlexRay": {"words": ["flexray"], "marks": ["flexray", "flex_ray"], "speed": "10 Mbit/s", "like": None},
    "SAE J1850": {"words": ["j1850"], "marks": ["j1850"], "speed": "10.4 kbit/s", "like": None},
    "SENT": {"words": ["sent protocol", "j2716", "sent receiver", "sent decoder"], "marks": ["sent", "j2716"], "speed": "3 us for a tick", "like": None},
    "Sony SIRC": {"words": ["sirc", "sony ir", "sony infrared", "sony remote"], "marks": ["sirc", "sony"], "speed": "600 us for a unit", "like": None},
    "DCC": {"words": ["dcc decoder", "digital command control", "dcc railway", "model railway"], "marks": ["dcc"], "speed": "116 us for a 1, 200 us for a 0", "like": None},
    "DShot": {"words": ["dshot"], "marks": ["dshot"], "speed": "300 kbit/s", "like": None},
    "Wiegand": {"words": ["wiegand"], "marks": ["wiegand"], "speed": "1 ms for a bit", "like": None},
    "DHT11 and DHT22": {"words": ["dht11", "dht22", "am2302"], "marks": ["dht", "dht11", "dht22", "am2302"], "speed": "about 78 us for a 0, 120 us for a 1", "like": None},
    "HX711": {"words": ["hx711"], "marks": ["hx711"], "speed": "500 kHz clock", "like": None},
    "Joybus (N64 and GameCube controller)": {"words": ["joybus", "n64 controller", "gamecube controller"], "marks": ["joybus", "joy_bus", "n64", "gamecube", "game_cube"], "speed": "4 us for a bit", "like": None},
    "HDMI CEC": {"words": ["hdmi cec", "hdmi-cec", "cec controller", "cec bus"], "marks": ["cec"], "speed": "2.4 ms for a bit", "like": None},
    "DCF77": {"words": ["dcf77", "dcf-77"], "marks": ["dcf77", "dcf"], "speed": "1 bit/s", "like": None},
    "IRIG-B": {"words": ["irig", "irig-b"], "marks": ["irig", "irigb"], "speed": "100 bit/s", "like": None},
    "BiSS": {"words": ["biss", "biss-c"], "marks": ["biss", "bissc", "bi_ss"], "speed": "1 MHz clock", "like": None},
    "EnDat": {"words": ["endat"], "marks": ["endat", "en_dat"], "speed": "1 MHz clock", "like": None},
    "ISO 14443": {"words": ["iso14443", "iso 14443"], "marks": ["iso14443"], "speed": "106 kbit/s", "like": None},
    "PT2262 and EV1527": {"words": ["pt2262", "pt2272", "ev1527", "sc2262"], "marks": ["pt2262", "pt2272", "ev1527", "sc2262"], "speed": "about 1.5 ms for a bit", "like": None},
    "Apple Desktop Bus": {"words": ["apple desktop bus"], "marks": ["adb"], "speed": "100 us for a bit", "like": None},
}
# Marks that say enough on their own: a part of the name may go on after them, as in modbusmaster. No other mark may do that.
SAFE = [
    "linbus", "modbus", "profibus", "iso7816", "smartcard", "em4100", "em4001", "em4102", "hdlc", "arinc", "spacewire", "flexray", "j1850", "j2716",
    "dshot", "wiegand", "dht11", "dht22", "am2302", "hx711", "joybus", "gamecube", "dcf77", "iso14443", "pt2262", "pt2272", "ev1527", "sc2262",
]
# A module with one of these parts in its name is a piece of a core and too easy to count, such as modbus_crc.
PIECES = ["baud", "baudrate", "prescaler", "divider", "clkdiv", "crc", "debounce", "debouncer", "fifo"]
# Repositories that one of us has opened and that are not in pool.json.
OPENED = [
    "adriaanswan/verilog-i2c-slave", "bertoldvdb/spi10m", "bhagwat-rahul/tinyqv-can-bus", "calonso88/tt_1-wire", "deanm1278/fpga_swd", "disdi/swdcap",
    "dl3yc/twister", "dmitriy0111/eth10base_t", "dudestin/tinyetherdeveloper", "freecores/ps2", "freecores/simple_spi", "jonathanburchmore/etherwav",
    "lispengineer/ethernetrepeater", "mayukhmali-das-instruct-sota-v1/serial-communication-using-verilog", "megalloid/i2c_master_controller",
    "mng2/slowwormusb", "n005/ethernet", "no2fpga/no2misc", "olofk/simple_spi", "pbing/usb", "rvalles/dbus_ti_link_uart_verilog", "secworks/uart",
    "skristiansson/i2s", "smartfoxdata/ps2_ascii", "suoglu/ir-transreceiver", "tejdabhankar/ws2812", "tommydag/can-bus-controller",
    "www-asics-ws/usb1_device", "xilinx/axi_1wire_host-design", "yz775/ethernet-fpga-direct", "zhelnio/10base_t_sandbox",
]
BENCH = re.compile(r"(^|[/_.\-])(tb|tbs|test|tests|testbench|testbenches|bench|sim|simulation|verif|formal)([/_.\-]|$)", re.I)
# What can be said of a core in the end. The numbers or the reason follow in the README.
RESULTS = ["runs on the chip", "proved, but fails its bench", "does not fit (words, slots or state)", "does not compile", "no shell possible"]

COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*|\"(?:[^\"\\\n]|\\.)*\"", re.S)
MODULE = re.compile(r"\bmodule\s+(\w+)(.*?)\bendmodule\b", re.S)       # used after COMMENTS are taken out


def rules_hash():
    rules = [COUNT, LANGUAGE, CUTOFF, MAX_KB, MAX_SOURCE, LICENCES, CHAIN, GENESIS, PERIOD, LEAD, PROTOCOLS, SAFE, PIECES, OPENED, BENCH.pattern, RESULTS]
    return hashlib.sha256(json.dumps(rules).encode()).hexdigest()


def script_hash():
    """Of this file. It is only recorded, a different one is no reason to stop."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


# the beacon

def round_after(seconds):
    """The number of the first round at or after a time in seconds since 1970."""
    return -((GENESIS - int(seconds)) // PERIOD) + 1


def seed_of(number):
    """The value of one round. It is the SHA-256 of the signature of the beacon, which is checked here."""
    request = urllib.request.Request(f"https://api.drand.sh/{CHAIN}/public/{number}", headers={"User-Agent": "core-draw"})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            value = json.load(answer)
    except urllib.error.HTTPError as err:
        if err.code == 425:
            sys.exit(f"Round {number} of the beacon has not come yet.")
        raise
    if value["round"] != number or hashlib.sha256(bytes.fromhex(value["signature"])).hexdigest() != value["randomness"]:
        sys.exit("The beacon gave a wrong answer.")
    return value["randomness"]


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
    if item["full_name"].lower() in by_hand:
        return "already in pool.json"
    if item["full_name"].lower() in OPENED:
        return "one of us has opened it"
    if licence not in LICENCES:
        return f"licence: {licence or 'none'}"
    if item["size"] > MAX_KB:
        return f"size: {item['size']} kB"
    return None


def tally(entries, protocol):
    """How many repositories a protocol has, and how many of them may be drawn. A repository can count for several protocols."""
    mine = [e for e in entries if protocol in e["protocols"]]
    return {"found": len(mine), "may_be_drawn": sum(e["left_out"] is None for e in mine)}


def utc(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def make_list():
    path = DRAWS / "candidates.json"
    if path.exists():
        sys.exit(f"{path.name} is there already. It is made once.")
    by_hand = {"/".join(c["repository"].rstrip("/").split("/")[-2:]).lower() for c in fetch.load_pool()}
    found = {}
    for protocol, rule in PROTOCOLS.items():
        items = {item["id"]: item for word in rule["words"] for item in search(word)}
        print(f"{protocol:38} {len(items)} repositories", flush=True)
        for item in items.values():
            entry = found.setdefault(item["id"], {
                "id": item["id"], "repository": item["html_url"], "protocols": [], "licence": (item.get("license") or {}).get("spdx_id"),
                "size_kb": item["size"], "left_out": repository_reason(item, by_hand)})
            entry["protocols"].append(protocol)
    number = round_after(time.time() + LEAD)
    out = {"about": "Made by draw.py list, before the seed was known.", "date": str(datetime.date.today()), "rules": rules_hash(),
           "script": script_hash(), "beacon": CHAIN, "round": number, "round_comes": utc(GENESIS + (number - 1) * PERIOD),
           "protocols": {protocol: tally(found.values(), protocol) for protocol in PROTOCOLS}, "repositories": sorted(found.values(), key=lambda e: e["id"])}
    DRAWS.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    good = sum(e["left_out"] is None for e in out["repositories"])
    print(f"{len(found)} repositories, {good} may be drawn")
    print(f"SHA-256 {hashlib.sha256(path.read_bytes()).hexdigest()}")
    print(f"The seed is round {number} of the beacon, at {out['round_comes']}. Commit the list before that.")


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


def draw_from(seed, protocol, entry, log):
    """Try one repository for one protocol. Returns a pool entry, or None and logs the reason."""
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
    marks = PROTOCOLS[protocol]["marks"]
    fitting = {}
    for name, places in modules.items():
        for path, text in places:
            if fits(name, marks) and has_ports(text) and not BENCH.search(name) \
                    and not re.search(r"\$(finish|stop|dumpfile)\b", text):
                fitting[name] = path
    inner = {used for name in fitting for _, text in modules[name] for used in uses(text, set(fitting)) if used != name}
    outer = order(seed, sorted(set(fitting) - inner), lambda name: f"{entry['id']}:{name}")
    if not outer:
        return log(f"no module of the protocol among {len(modules)}")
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
            "name": f"{name}_{owner_name.split('/')[0]}".lower().replace("-", "_"), "protocol": protocol, "speed": PROTOCOLS[protocol]["speed"],
            "like": PROTOCOLS[protocol]["like"], **core,
            "include_dirs": folders, "top": name, "parameters": {}, "shell": None,
            "inout": bool(re.search(r"\binout\b", own)),
            "clock_edges": sorted(set(re.findall(r"\b(?:pos|neg)edge\s+\w+", text))),
            "notes": "Drawn by lot. The licence is what GitHub detects, it still has to be read.", "status": "elaborates in Icarus Verilog",
            "result": None,
        }
    return log("no module is left")


def make_draw():
    path, out = DRAWS / "candidates.json", DRAWS / "drawn.json"
    if not path.exists():
        sys.exit("There is no list yet, run draw.py list first.")
    if out.exists():
        sys.exit(f"{out.name} is there already. There is one draw.")
    listed = json.loads(path.read_text(encoding="utf-8"))
    if listed["rules"] != rules_hash():
        sys.exit("The rules have changed since the list was made.")
    seed = seed_of(listed["round"])
    result = {"beacon": CHAIN, "round": listed["round"], "seed": seed, "list_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "rules": rules_hash(),
              "script": script_hash(), "icarus": icarus_version(), "protocols": [], "cores": [], "rejected": []}
    for place, protocol in enumerate(order(seed, PROTOCOLS, lambda name: name), 1):
        if len(result["cores"]) == COUNT:
            break
        mine = [e for e in listed["repositories"] if e["left_out"] is None and protocol in e["protocols"]]
        turn = {"place": place, "protocol": protocol, "may_be_drawn": len(mine), "tried": 0, "core": None}
        result["protocols"].append(turn)
        for entry in order(seed, mine, lambda e: e["id"]):
            turn["tried"] += 1

            def log(reason):
                result["rejected"].append({"protocol": protocol, "repository": entry["repository"], "reason": reason})
                print(f"{place:3} {protocol}: out   {entry['repository']}: {reason}", flush=True)

            if any(core["repository"] == entry["repository"] for core in result["cores"]):
                log("already drawn for another protocol")
                continue
            try:
                core = draw_from(seed, protocol, entry, log)
            except (fetch.FetchError, urllib.error.HTTPError, OSError) as err:
                core = log(f"could not be read: {type(err).__name__} {err}"[:200])
            if core:
                turn["core"] = core["top"]
                result["cores"].append(core)
                print(f"{place:3} {protocol}: TAKEN {entry['repository']}: {core['top']}", flush=True)
                break
        else:
            print(f"{place:3} {protocol}: no core, the next protocol moves up", flush=True)
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(f"{len(result['cores'])} of {COUNT} cores drawn from {len(result['protocols'])} protocols, {len(result['rejected'])} lines of rejections, in {out.name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("list", help="search and write the list of candidates, once")
    sub.add_parser("draw", help="draw the cores from the list, once, after the round of the beacon that it names")
    make_list() if ap.parse_args().what == "list" else make_draw()


if __name__ == "__main__":
    main()
