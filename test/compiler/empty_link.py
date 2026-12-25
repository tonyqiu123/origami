"""What a link shows while it is empty is not promised, and it may change in the middle of a pass. This tries what the proof makes of it.

  python test/compiler/empty_link.py

A design may load such a byte. If two registers load it, they are equal in Verilog, and on the chip they need not be: the proof has to reject that.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from origami.build import build                                                                    # noqa: E402

SHELL = """module {name} (input clk, input rst, input [4:0] ui_in, input [7:0] in_data, input in_valid, output in_ready, output [7:0] uio_out, output [5:0] uo_out);
  reg [7:0] a, b; assign in_ready = ui_in[0], uio_out = a, uo_out = b[5:0] ^ {{4'd0, b[7:6]}};
  always @(posedge clk) if (rst) begin a <= 0; b <= 0; end else begin {body} end
endmodule
"""
CASES = [('one_load', True, 'if (ui_in[0]) a <= in_data; else b <= a;'),
         ('two_loads', False, 'if (ui_in[0]) begin a <= in_data; b <= in_data; end'),
         ('two_loads_of_a_byte', True, 'if (ui_in[0] & in_valid) begin a <= in_data; b <= in_data; end')]


def main():
    work, bad = os.path.join(ROOT, 'build', 'empty_link'), 0
    os.makedirs(work, exist_ok=True)
    for name, right, body in CASES:
        file = os.path.join(work, name + '.v')
        open(file, 'w').write(SHELL.format(name=name, body=body))
        try: build([file], name, do_prove=True, log=lambda *_: None); got = True
        except RuntimeError as e:
            if 'is not proved' not in str(e): raise
            got = False
        bad += got != right
        print(f'{"ok   " if got == right else "WRONG"} {name}: {"proved" if got else "rejected"}', flush=True)
    return bad


if __name__ == '__main__': sys.exit(1 if main() else 0)
