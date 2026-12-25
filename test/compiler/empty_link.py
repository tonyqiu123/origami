"""What a link shows while it is empty is not promised, and it may change in the middle of a pass. This tries what the proof makes of it.

  python test/compiler/empty_link.py

A design may load such a byte. If two registers load it, they are equal in Verilog. On the chip they are only if the program reads the link once, and the compiler
takes care of that. With this care switched off the proof has to reject the program.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from origami.build import build                                                                    # noqa: E402
from origami.compile import Problem                                                               # noqa: E402

SHELL = """module {name} (input clk, input rst, input [4:0] ui_in, input [7:0] in_data, input in_valid, output in_ready, output [7:0] uio_out, output [5:0] uo_out);
  reg [7:0] a, b; assign in_ready = ui_in[0], uio_out = a, uo_out = b[5:0] ^ {{4'd0, b[7:6]}};
  always @(posedge clk) if (rst) begin a <= 0; b <= 0; end else begin {body} end
endmodule
"""
TWO = 'if (ui_in[0]) begin a <= in_data; b <= in_data; end'
CASES = [('one_load', True, True, 'if (ui_in[0]) a <= in_data; else b <= a;'),
         ('two_loads', True, True, TWO),
         ('two_loads_and_two_reads', True, False, TWO),
         ('one_or_the_other', True, True, 'if (ui_in[0]) a <= in_data; if (ui_in[1]) b <= in_data;'),
         ('a_load_and_its_parity', True, True, 'if (ui_in[0]) begin a <= in_data; b[0] <= ^in_data; end'),
         ('two_loads_of_a_byte', False, True, 'if (ui_in[0] & in_valid) begin a <= in_data; b <= in_data; end')]


def main():
    work, bad = os.path.join(ROOT, 'build', 'empty_link'), 0
    os.makedirs(work, exist_ok=True)
    care = Problem.loose_bits
    for name, loose, right, body in CASES:
        found = []
        def bits(p): found[:] = care(p); return found if right else []
        Problem.loose_bits = bits
        file = os.path.join(work, name + '.v')
        open(file, 'w').write(SHELL.format(name=name, body=body))
        try: build([file], name, do_prove=True, log=lambda *_: None); got = True
        except RuntimeError as e:
            if 'is not proved' not in str(e): raise
            got = False
        ok = got == right and bool(found) == loose; bad += not ok
        print(f'{"ok   " if ok else "WRONG"} {name}: {"proved" if got else "rejected"}, {len(found)} bits of link in matter without a byte', flush=True)
    return bad


if __name__ == '__main__': sys.exit(1 if main() else 0)
