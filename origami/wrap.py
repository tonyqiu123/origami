"""Makes a Verilog module with the name and ports of a source core, but with the chip's own RTL inside.

A test bench written for the core then runs on the chip without a change. Inside is one origami_slot and its
program memory, loaded with the compiled program at time 0. In every period of the core's clock it runs one pass.
The pass starts shortly before the clock edge, so that inputs are sampled where the core would sample them.
For this to look the same from outside, no output may depend on an input in the same clock. That is checked here.
"""
from . import isa


def wrapper(r, name, ports, inputs, outputs, clock_ps, params=None, fixed=None, clk='clk'):
    """ports: {name: (direction, width)}. inputs, outputs: {port: [bit addresses]} as given to Problem."""
    g = r.p.g
    ins = {n for n in g.pi_name if g.pi_name[n][0] == 'i'}
    comb = [a for a, l in r.p.out.items() if g.support([l]) & ins]
    if comb: raise ValueError('an output depends on an input in the same clock, this wrapper cannot show that')
    n = r.n
    commit = r.s.commit or 0
    tick = 40                                   # ps per chip clock, only a simulation number
    lead = (commit + 8) * tick
    assert (n + 6) * tick < clock_ps, 'the pass does not fit the test bench clock'
    pins = ['1\'b0'] * 13
    v = [f'// Made by origami/wrap.py: {name} as a program on the chip. {n} words, one pass for each clock.',
         '`timescale 1ps/1ps', '`default_nettype none']
    ps = ''.join(f'parameter {k} = {d}, ' for k, d in (params or {}).items())[:-2]
    decl = ',\n'.join(f'    {"input " if d == "input" else "output"} wire {f"[{w - 1}:0] " if w > 1 else ""}{p}' for p, (d, w) in ports.items())
    v.append(f'module {name}{f" #({ps})" if ps else ""} (\n{decl}\n);')
    for p, addrs in inputs.items():
        if p not in ports: continue
        for i in range(ports[p][1]): pins[addrs[i] - 192] = f'{p}[{i}]' if ports[p][1] > 1 else p
    v.append('    wire [12:0] pins = {' + ', '.join(reversed(pins)) + '};')
    v.append('''    wire [21:0] staged; wire commit; wire m_en, m_wr; wire [7:0] m_addr; wire [63:0] mem_q;
    reg fclk = 0, rst_n = 0, go = 0;
    reg [21:0] pin_q;
    always @(posedge fclk) if (commit) pin_q <= staged;''')
    for p, addrs in outputs.items():
        if p not in ports: continue
        w = ports[p][1]
        v.append(f'    assign {p} = {{' + ', '.join(f'pin_q[{addrs[i] - 224}]' for i in reversed(range(w))) + '};')
    v.append('''    // the host's "step" setting starts one pass
    origami_slot slot (.clk(fclk), .rst_n(rst_n), .h_addr(8'd11), .h_word(64'd1), .h_mem_wr(1'b0), .h_mem_rd(1'b0), .h_inj(1'b0),
        .h_cfg_wr(go), .h_push(1'b0), .h_pop(1'b0), .levels(), .peek(), .m_en(m_en), .m_wr(m_wr), .m_addr(m_addr), .mem_q(mem_q),
        .pins(pins), .staged(staged), .commit(commit), .own(), .src(), .x_valid(1'b0), .x_data(8'd0), .x_take(),
        .o_valid(), .o_data(), .o_take(1'b0), .late());
    origami_mem mem (.clk(fclk), .en(m_en), .wr(m_wr), .addr(m_addr), .din(64'd0), .dout(mem_q));''')
    img = r.image
    num = sum(b << 8 * i for i, b in enumerate(img))
    st = num >> 8 & (1 << 184) - 1
    v.append(f'    initial begin\n        #1 rst_n = 1; #1;\n        slot.sheet.st = 184\'h{st:x}; slot.sheet.flags = 7\'h{img[0] >> 1:x};')
    v.append(f'        slot.sheet.so = {{8\'h{img[31]:x}, 6\'h{img[30] & 63:x}, 8\'h{img[29]:x}, 8\'h{img[28]:x}}};')
    v.append(f'        pin_q = 22\'h{(img[30] & 63) << 16 | img[29] << 8 | img[28]:x};')
    for k, w in enumerate(r.words): v.append(f"        mem.sram.i_SRAM_1P_behavioral_bm_bist.memory[{k}] = 64'h{w.encode():016x};")
    v.append('    end')
    v.append(f'''    task tick(input integer count); integer i;
        for (i = 0; i < count; i = i + 1) begin #{tick // 2} fclk = 1; #{tick // 2} fclk = 0; end
    endtask
    always @(posedge {clk}) begin
        #{clock_ps - lead} go = 1; tick(1); go = 0; tick({n + 5});
    end''')
    for p, val in (fixed or {}).items():
        if p in ports and p != 'rst':
            v.append(f'''    // {p} is a constant of the compiled program: the test bench must use the same value
    always @(posedge {clk}) if ({p} !== {val}) begin $display("{p} is %d, the program was made for {val}", {p}); $fatal(1); end''')
    v.append('endmodule\n`default_nettype wire\n')
    return '\n'.join(v)
