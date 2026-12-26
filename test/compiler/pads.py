"""Is an inout port taken apart in the right way?

    python test/compiler/pads.py                needs Icarus Verilog, and a Yosys with read_slang for the second check

pads.v has cores with inout ports, written in the ways that open cores use. For each of them
  1. source.py simulates the source next to the netlist that the compiler starts from. In the source, origami/pad.v tells by the strength of the
     level if the core drives the wire. The compiler works the enable out from the places where the source says z. Those are two independent ways.
  2. reader.py proves that the netlist is the same if slang reads the source.
  3. the program is compiled and proved.
Then the step that keeps a register and its pin apart is switched off, and the simulation has to reject the two that need it.
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
import reader                                                                         # noqa: E402
import source                                                                         # noqa: E402
from origami import front, pads                                                       # noqa: E402
from origami.build import build                                                       # noqa: E402

FILES = pads.with_pad([os.path.join(HERE, 'pads.v')])
# Other ways to drive a wire. Each is either taken for what it means or refused, True says that it must be the same as the source.
# With this timescale pad.v once took the simulation a million times longer
SHELL = """`timescale 1fs/1fs
module NAME (input wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in, output wire [5:0] uo_out,
    input wire [7:0] in_data, input wire in_valid, output wire in_ready, output wire [7:0] out_data, output wire out_valid, input wire out_ready);
    assign uio_out[7:1] = 0, uio_oe[7:1] = 0, uo_out[5:1] = 0, in_ready = 1, out_data = 0, out_valid = 0;
    wire line; origami_pad pad (.clk(clk), .pad(line), .in(uio_in[0]), .out(uio_out[0]), .oe(uio_oe[0]));
    NAME_core core (clk, ui_in[0], ui_in[1], line, uo_out[0]);
endmodule
module NAME_core (input wire clk, input wire v, input wire on, inout wire line, output wire seen);
    LINE
    assign seen = line;
endmodule
"""
OTHER = {'plain': ("assign line = on ? v : 1'bz;", True), 'strength': ('assign (strong0, highz1) line = v;', 'refused'), 'pull': ("pullup (line); assign line = on ? 1'b0 : 1'bz;", 'refused'),
         'pull_strength': ("assign (pull1, pull0) line = 1'b1; assign line = on ? 1'b0 : 1'bz;", 'refused'), 'named_pull': ("pullup p (line); assign line = on ? 1'b0 : 1'bz;", 'refused'), 'on_high': ('bufif1 (line, v, on);', True), 'on_low': ('bufif0 b (line, v, on);', True),
         'inverting': ('notif1 (line, v, on);', True),
         'inverting_low': ('notif0 (line, v, on);', 'refused'), 'wire_through': ('wire w; tran (line, w); assign w = on ? v : 1\'bz;', 'refused'), 'switch': ('tranif1 (line, v, on);', 'refused')}
LOST = ('z_register', 'inner_register', 'same_clock', 'two_edges', 'never_set')         # slang writes x for these z, see reader.py
GOOD = ['open_drain', 'z_register', 'byte_bus', 'two_drivers', 'inner_register', 'same_clock', 'two_edges', 'never_set']


def main():
    wrong = 0

    def say(ok, what, text):
        nonlocal wrong
        wrong += not ok; print(f'{"ok   " if ok else "WRONG"} {what}: {text}', flush=True)
    for top in GOOD:
        ok, text = source.same('pads_' + top, top, FILES, {}, 20000)
        say(ok and int(re.match(r'\d+', text)[0]) > 1_000_000, f'{top}, simulation', text)
        ok, text, _ = reader.prove(reader.read(FILES, top, {}, False, False), reader.read(FILES, top, {}, False, True), True, True)
        say(ok and ('Not compared' in text) == (top in LOST), f'{top}, slang', text)
        try: r, _, proof = build(FILES, top); say(proof['proved'], f'{top}, program', f'{r.n} words, proved')
        except Exception as e:
            say(False, f'{top}, program', f'{type(e).__name__}: {e}')
            for f in re.findall(r'see (\S+\.log)', str(e)): print(open(f).read()[-3000:])
    try: front.Design(FILES, 'no_pin'); say(False, 'no_pin', 'accepted')
    except front.SourceError as e: say('is no pin' in str(e), 'no_pin, refused', str(e))
    # Its clocks are pins, so it acts up to one virtual clock later than the source, and the two cannot be compared clock by clock
    ok, text = source.same('pads_pin_clocks', 'pin_clocks', FILES, {}, 20000); say(ok is None, 'pin_clocks, simulation', text)
    ok, text, _ = reader.prove(reader.read(FILES, 'pin_clocks', {}, False, False), reader.read(FILES, 'pin_clocks', {}, False, True), True, True); say(ok, 'pin_clocks, slang', text)
    try: r, _, proof = build(FILES, 'pin_clocks'); say(proof['proved'], 'pin_clocks, program', f'{r.n} words, proved')
    except Exception as e: say(False, 'pin_clocks, program', f'{type(e).__name__}: {e}')
    os.makedirs(front.CACHE, exist_ok=True)
    for name, (line, right) in OTHER.items():
        path = os.path.join(front.CACHE, f'pad_{name}.v')
        with open(path, 'w') as f: f.write(SHELL.replace('NAME', name).replace('LINE', line))
        try: ok, text = source.same('pads_' + name, name, pads.with_pad([path]), {}, 20000)
        except front.SourceError as e: ok, text = 'refused', ' '.join(str(e).split())[-260:]
        except subprocess.CalledProcessError as e: ok, text = False, e.stderr[-600:]
        say(ok == right, f'{name}: {line}', text if ok == 'refused' else f'{"the same" if ok else "DIFFERENT"}, {text}')
    pads.arrows = lambda text: text
    for top in ('z_register', 'inner_register'):
        try: ok, text = source.same('pads_blind_' + top, top, FILES, {}, 20000)
        except (front.SourceError, KeyError) as e: ok, text = False, f'{type(e).__name__}: {e}'
        say(not ok, f'{top}, register and pin taken for one', f'{"accepted" if ok else "rejected"}, {text}')
    sys.exit(bool(wrong))


if __name__ == '__main__': main()
