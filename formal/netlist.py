#!/usr/bin/env python3
"""Prove that the netlist of the finished layout does what the RTL does.

    netlist.py NETLIST.nl.v CELLS.lib [--planted]       needs yosys and yosys-abc

Both sides become plain gates and registers. The memories are the same box in both. Every register of the RTL is looked up in the netlist by its
name. The wire with that name may be a register, or a register and an inverter, because the library has no register that resets to 1. So the state
of the RTL is a function of the state of the netlist. Then we prove, for every state and every input at once:

    - each register of the RTL gets the same next value on both sides, the same reset signal and the same value in reset,
    - each output pin and each pin of a memory has the same value on both sides,
    - none of these values is ever undefined (x) in the RTL. Yosys puts an x where a shift moves in bits from outside a vector.

From reset on, both sides are then the same for ever (induction over the clocks). Registers of the RTL that have no wire in the netlist must be
ones that nothing depends on: they are free on the RTL side, and the proof fails if one of them matters.

The functions of the cells come from the library file. That each cell does what its function says is not proved here, and time is not looked at.

--planted COUNT changes one gate of the netlist at a time. The proof must reject the change, or else no difference may show up in 2,000 random states
either: some gates do not matter, for example those of a hold on a value that cannot change. It also gives a register another reset value, another
clock edge and no reset, and makes one value of the RTL undefined. Those must all be rejected.
"""
import json
import os
import random
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
FILES = ["project.v", "slot.v", "sheet.v", "exec.v", "link.v", "host_spi.v", "mem.v"]
BOX = os.path.join(SRC, "sram_bb.v")
TOP = "tt_um_tonyqiu123_origami"
GATES = {"$_AND_", "$_OR_", "$_XOR_", "$_NOT_", "$_MUX_", "$_BUF_", "$_NAND_", "$_NOR_", "$_XNOR_"}


def yosys(script, folder):
    path = os.path.join(folder, "run.ys")
    with open(path, "w") as f:
        f.write(script)
    r = subprocess.run(["yosys", "-q", path], capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout[-2000:] + r.stderr[-2000:])


def read_rtl(folder, src=SRC, last=""):
    out = os.path.join(folder, "rtl.json")
    files = " ".join(os.path.join(src, f) for f in FILES)
    yosys(f"read_verilog -sv {files} {BOX}\nhierarchy -check -top {TOP}\nproc\nflatten -noscopeinfo\nopt_clean\nmemory_map\nopt_clean\ndffunmap\n"
          f"techmap\nopt_clean\n{last}\nwrite_json {out}\n", folder)
    return Side(json.load(open(out)))


def read_netlist(netlist, cells, folder):
    out = os.path.join(folder, "netlist.json")
    yosys(f"read_liberty -ignore_miss_func {cells}\nread_verilog {BOX}\nread_verilog {netlist}\nhierarchy -check -top {TOP}\nflatten -noscopeinfo\n"
          f"techmap\nopt_clean\nwrite_json {out}\n", folder)
    return Side(json.load(open(out)))


class Side:
    """One side as gates: who drives each bit, the registers, the memories, and the names of the bits."""

    def __init__(self, data):
        m = data["modules"][TOP]
        self.driver, self.registers, self.boxes, self.names, self.bit_of = {}, {}, {}, {}, {}
        self.inputs = {f"{p}[{i}]": b for p, v in m["ports"].items() if v["direction"] == "input" for i, b in enumerate(v["bits"])}
        self.outputs = {f"{p}[{i}]": b for p, v in m["ports"].items() if v["direction"] == "output" for i, b in enumerate(v["bits"])}
        for name, c in m["cells"].items():
            pins, kind = c["connections"], c["type"]
            if kind in GATES:
                self.driver[pins["Y"][0]] = (kind, [pins[p][0] for p in "ABS" if p in pins])
            elif re.match(r"\$_DFF_P[NP][01]_$", kind):
                self.registers[pins["Q"][0]] = (pins["D"][0], pins["R"][0], kind[7] == "P", int(kind[8]), pins["C"][0])
            elif not kind.startswith("$"):
                self.boxes[name.strip()] = {f"{p}[{i}]": (c["port_directions"][p], b) for p, bits in pins.items() for i, b in enumerate(bits)}
            else:
                sys.exit(f"cell {name} of type {kind} is not handled")
        for name, w in m["netnames"].items():
            for i, b in enumerate(w["bits"]):
                n = name if len(w["bits"]) == 1 else f"{name}[{i + w.get('offset', 0)}]"
                self.names.setdefault(b, []).append(n.strip())
                self.bit_of[n.strip()] = b


class Aig:
    """And-inverter graph with sharing. A literal is 2 * node, plus 1 if inverted. 0 is false, 1 is true."""

    def __init__(self):
        self.count, self.ands, self.table, self.input_names = 0, [], {}, []

    def input(self, name):
        assert not self.ands, "inputs come first"
        self.count += 1
        self.input_names.append(name)
        return 2 * self.count

    def and_(self, a, b):
        a, b = max(a, b), min(a, b)
        if b == 0 or a == b ^ 1:
            return 0
        if b == 1 or a == b:
            return a
        if (a, b) not in self.table:
            self.count += 1
            self.ands.append((2 * self.count, a, b))
            self.table[a, b] = 2 * self.count
        return self.table[a, b]

    def gate(self, kind, v):
        if kind in ("$_NAND_", "$_NOR_", "$_XNOR_"):
            return self.gate(kind.replace("$_N", "$_").replace("$_XN", "$_X"), v) ^ 1
        if kind == "$_AND_":
            return self.and_(*v)
        if kind == "$_OR_":
            return self.and_(v[0] ^ 1, v[1] ^ 1) ^ 1
        if kind == "$_NOT_":
            return v[0] ^ 1
        if kind == "$_BUF_":
            return v[0]
        if kind == "$_XOR_":
            return self.and_(self.and_(v[0], v[1] ^ 1) ^ 1, self.and_(v[0] ^ 1, v[1]) ^ 1) ^ 1
        return self.and_(self.and_(v[0], v[2] ^ 1) ^ 1, self.and_(v[1], v[2]) ^ 1) ^ 1

    def run(self, inputs, ones=1):
        """The value of every literal. Each input is a number whose bits are separate states, ones has a 1 for each of them."""
        v = [0] + list(inputs) + [0] * len(self.ands)
        for y, a, b in self.ands:
            v[y >> 1] = (v[a >> 1] ^ -(a & 1) & ones) & (v[b >> 1] ^ -(b & 1) & ones)
        return lambda literal: v[literal >> 1] ^ -(literal & 1) & ones

    def write(self, path, outputs):
        def number(n):
            out = bytearray()
            while n > 127:
                out.append(n & 127 | 128)
                n >>= 7
            out.append(n)
            return bytes(out)
        i = len(self.input_names)
        with open(path, "wb") as f:
            f.write(f"aig {self.count} {i} 0 {len(outputs)} {len(self.ands)}\n".encode())
            f.write("".join(f"{o}\n" for o in outputs).encode())
            for y, a, b in self.ands:
                f.write(number(y - a) + number(a - b))


def undefined(aig, kind, v, x):
    """When is the output of a gate undefined? v: its inputs, x: when they are undefined."""
    either = lambda a, b: aig.and_(a ^ 1, b ^ 1) ^ 1
    if not any(x):
        return 0
    if kind in ("$_NOT_", "$_BUF_"):
        return x[0]
    if kind in ("$_XOR_", "$_XNOR_"):
        return either(x[0], x[1])
    if kind == "$_MUX_":            # an undefined select makes the output undefined
        return either(x[2], either(aig.and_(x[0], v[2] ^ 1), aig.and_(x[1], v[2])))
    zero = 0 if kind in ("$_AND_", "$_NAND_") else 1        # the value of one input that decides the output alone
    decides = lambda i: aig.and_(v[i] ^ zero ^ 1, x[i] ^ 1)
    return aig.and_(either(x[0], x[1]), aig.and_(decides(0) ^ 1, decides(1) ^ 1))


def value(side, aig, known, bit, x=None):
    """The literal of a bit, from what is known about inputs, registers and memories.

    x: for the RTL, the literal that says when a bit is undefined. The netlist has no undefined bits.
    """
    stack = [bit]
    while stack:
        b = stack[-1]
        if b in known:
            stack.pop()
        elif b in ("0", "1"):
            known[b] = int(b)
        elif b == "x" and x is not None:
            known[b], x[b] = 0, 1
        elif b not in side.driver:
            sys.exit(f"bit {b} {side.names.get(b, [])[:3]} has no driver")
        else:
            kind, pins = side.driver[b]
            open_ = [p for p in pins if p not in known]
            if open_:
                stack += open_
            else:
                known[b] = aig.gate(kind, [known[p] for p in pins])
                if x is not None:
                    x[b] = undefined(aig, kind, [known[p] for p in pins], [x.get(p, 0) for p in pins])
    return known[bit]


def depends(side, bit, on):
    """The registers among `on` that the logic in front of a bit reads."""
    seen, stack, found = set(), [bit], set()
    while stack:
        b = stack.pop()
        if b in on:
            found.add(b)
        elif b not in seen and b in side.driver:
            seen.add(b)
            stack += side.driver[b][1]
    return found


def compare(rtl, net, folder):
    """Returns (verdict, text)."""
    aig = Aig()
    known_rtl, known_net = {}, {}
    if rtl.inputs.keys() != net.inputs.keys() or rtl.outputs.keys() != net.outputs.keys() or rtl.boxes.keys() != net.boxes.keys():
        return False, "the ports or the memories have other names"
    for n in rtl.inputs:
        known_rtl[rtl.inputs[n]] = known_net[net.inputs[n]] = aig.input(n)
    for box, pins in rtl.boxes.items():
        for p, (direction, b) in pins.items():
            if direction == "output":
                known_rtl[b] = known_net[net.boxes[box][p][1]] = aig.input(f"{box}.{p}")
    for q in net.registers:
        known_net[q] = aig.input("netlist " + net.names[q][0])
    where, lost = {}, {}                    # register of the RTL: (bit of the netlist, 1 if inverted)
    for q in rtl.registers:
        n = next((n for n in rtl.names[q] if net.bit_of.get(n) in net.registers or net.bit_of.get(n) in net.driver), None)
        if n is None:
            lost[q] = aig.input("rtl only " + rtl.names[q][0])
        else:
            where[q] = net.bit_of[n], 0
    for q, (b, i) in where.items():
        known_rtl[q] = value(net, aig, known_net, b)

    # A register without a name in the netlist may be there inverted, or merged with another one that is always equal. Then its next value and its
    # value in reset are those of that register. This only finds the pair, what is proved below holds for it as for every other one.
    twins, x = {}, {}
    for q, (d, r, positive, v, c) in net.registers.items():
        d = value(net, aig, known_net, d)
        twins[d, v], twins[d ^ 1, v ^ 1] = (q, 0), (q, 1)
    found = True
    while found:
        found = False
        for q in list(lost):
            d, r, positive, v, c = rtl.registers[q]
            if depends(rtl, d, lost):
                continue
            twin = twins.get((value(rtl, aig, known_rtl, d, x), v))
            if twin:
                where[q], known_rtl[q], found = twin, known_net[twin[0]] ^ twin[1], True
                del lost[q]
    known_rtl.update(lost)
    lost = [rtl.names[q][0] for q in lost]

    # The next value of the wire that stands for a register: the same function, of the next values of the netlist's registers. In reset likewise
    follow, in_reset = {"0": 0, "1": 1}, {"0": 0, "1": 1}
    clk = known_net[net.inputs["clk[0]"]]
    for q, (d, r, positive, v, c) in net.registers.items():
        follow[q], in_reset[q] = value(net, aig, known_net, d), v
    left, right, what, loose = [], [], [], 0

    def both(name, bit, b):
        nonlocal loose
        a = value(rtl, aig, known_rtl, bit, x)
        what.append(name)
        left.append(a)
        right.append(b)
        if x.get(bit, 0):
            loose += 1
            what.append(name + " is undefined")
            left.append(x[bit])
            right.append(0)
    for q, (b, inverted) in where.items():
        d, r, positive, v, c = rtl.registers[q]
        name = rtl.names[q][0]
        both("next " + name, d, value(net, aig, follow, b) ^ inverted)
        both("reset value of " + name, str(v), value(net, aig, in_reset, b) ^ inverted)
        # All registers of the netlist that this one is made of have the same clock and the same reset as in the RTL
        if value(rtl, aig, known_rtl, c, x) != clk:
            return False, f"{name} is not clocked by clk in the RTL"
        reset = value(rtl, aig, known_rtl, r, x) ^ positive
        for n in depends(net, b, net.registers):
            d, r, positive, v, c = net.registers[n]
            if value(net, aig, known_net, c) != clk or value(net, aig, known_net, r) ^ positive != reset:
                return False, f"{name} has another clock or another reset in the netlist"
    for n in rtl.outputs:
        both("output " + n, rtl.outputs[n], value(net, aig, known_net, net.outputs[n]))
    for box, pins in rtl.boxes.items():
        for p, (direction, b) in pins.items():
            if direction == "input":
                both(f"{box}.{p}", b, value(net, aig, known_net, net.boxes[box][p][1]))
    return aig, left, right, what, lost, len(where), loose


def prove(rtl, net, folder):
    r = compare(rtl, net, folder)
    if r[0] is False:
        return r
    aig, left, right, what, lost, paired, loose = r
    a, b = os.path.join(folder, "a.aig"), os.path.join(folder, "b.aig")
    open_ = [i for i in range(len(what)) if left[i] != right[i]]
    text = (f"a netlist of {len(net.driver)} gates. {paired} registers of the RTL paired with {len(net.registers)} of the netlist, {len(lost)} only in the RTL, "
            f"{len(what) - loose} values to compare, {len(open_)} by the solver. "
            f"For {loose} of them it is also proved that they are never undefined")
    if not open_:
        return True, text
    aig.write(a, [left[i] for i in open_])
    aig.write(b, [right[i] for i in open_])
    out = subprocess.run(["yosys-abc", "-c", f"&r {a}; &cec -v {b}"], capture_output=True, text=True).stdout
    if re.findall(r"Networks are ([^.]*)", out)[-1:] == ["equivalent"]:
        return True, text
    m = re.search(r"INPUT: a = \d+'h([0-9A-F]+)", out)
    if not m:
        return False, text + "\n" + out[-1500:]
    state = int(m.group(1), 16)
    seen = aig.run([state >> i & 1 for i in range(len(aig.input_names))])
    wrong = [what[i] for i in open_ if seen(left[i]) != seen(right[i])]
    return False, text + f"\nin one state {len(wrong)} values differ: " + ", ".join(wrong[:20]) + "\nonly in the RTL: " + ", ".join(sorted(lost)[:40])


OTHER = {"$_AND_": "$_OR_", "$_OR_": "$_AND_", "$_NAND_": "$_NOR_", "$_NOR_": "$_NAND_", "$_XOR_": "$_OR_", "$_XNOR_": "$_NOR_", "$_NOT_": "$_BUF_",
         "$_BUF_": "$_NOT_"}


def planted(rtl, net, folder, count):
    random.seed(1)
    used, stack = set(), list(net.outputs.values()) + [d for d, *_ in net.registers.values()]
    stack += [b for pins in net.boxes.values() for direction, b in pins.values() if direction == "input"]
    while stack:                                # only gates that something reads
        b = stack.pop()
        if b in net.driver and b not in used:
            used.add(b)
            stack += net.driver[b][1]
    rejected = harmless = 0
    good = True
    for b in random.sample(sorted(used), count):
        kind, pins = net.driver[b]
        net.driver[b] = ("$_MUX_", [pins[1], pins[0], pins[2]]) if kind == "$_MUX_" else (OTHER[kind], pins)
        if not prove(rtl, net, folder)[0]:
            rejected += 1
        elif differs(compare(rtl, net, folder)):
            print(f"WRONG: the proof accepts another {kind} at {net.names[b][:3]}, and a random state shows the difference")
            good = False
        else:
            harmless += 1
        net.driver[b] = kind, pins
    print(f"{count} gates changed: {rejected} rejected, {harmless} accepted and no difference in 2,000 random states", flush=True)
    q = random.choice([q for q in sorted(net.registers) if any(n in rtl.bit_of for n in net.names[q])])
    d, r, positive, v, c = net.registers[q]
    for name, changed in (("another value in reset", (d, r, positive, 1 - v, c)), ("no reset", (d, "1", positive, v, c)),
                          ("the reset the wrong way round", (d, r, not positive, v, c)), ("another clock", (d, r, positive, v, r))):
        net.registers[q] = changed
        accepted = prove(rtl, net, folder)[0]
        print(f"{name}: " + ("ACCEPTED" if accepted else "rejected"), flush=True)
        good &= not accepted
    net.registers[q] = d, r, positive, v, c
    q = next(q for q in rtl.registers if any(n in net.bit_of for n in rtl.names[q]))
    d, *rest = rtl.registers[q]
    rtl.registers[q] = ("x", *rest)
    accepted = prove(rtl, net, folder)[0]
    print("an undefined value in the RTL: " + ("ACCEPTED" if accepted else "rejected"))
    rtl.registers[q] = (d, *rest)
    return good and not accepted


def differs(result):
    aig, left, right = result[:3]
    for i in range(32):                         # 64 states at once
        see = aig.run([random.getrandbits(64) for _ in aig.input_names], (1 << 64) - 1)
        if any(see(a) != see(b) for a, b in zip(left, right)):
            return True
    return False


def main():
    netlist, cells = sys.argv[1:3]
    with tempfile.TemporaryDirectory() as folder:
        rtl, net = read_rtl(folder), read_netlist(netlist, cells, folder)
        good, text = prove(rtl, net, folder)
        print(("proved: " if good else "NOT PROVED: ") + text, flush=True)
        if good and "--planted" in sys.argv:
            good = planted(rtl, net, folder, int(sys.argv[sys.argv.index("--planted") + 1]))
        return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
