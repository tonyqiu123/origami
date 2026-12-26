"""Makes a Verilog module with the name and ports of a source core, but with the chip's own RTL inside.

A test bench written for the core then runs on the chip without a change. Inside is one origami_slot and its
program memory, loaded with the compiled program at time 0. In every period of the core's clock it runs one pass.
The pass starts shortly before the clock edge, so that inputs are sampled where the core would sample them.
For this to look the same from outside, no output may depend on an input in the same clock. That is checked here.

What `wrapper` does not show: speed, because the chip clock here is far faster than the real one so that a pass fits into any
bench clock; and the time from chip reset to the first commit, because the pins start at the program's starting levels.
`shell_wrapper` below runs at the real clock rate.

Inputs that a test bench leaves unknown (x) reach the program as random levels, new in each pass. Passing x on would only test the
simulator: a table lookup with one x in its index gives x even when the result does not depend on that bit.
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
    v.append('    wire [12:0] raw = {' + ', '.join(reversed(pins)) + '};')
    v.append("""    // a real pin reads 0 or 1. Where the bench drives x or z, each pass gets a random level, so the program must not depend on it
    reg [12:0] noise = 0; wire [12:0] pins;
    genvar pg; generate for (pg = 0; pg < 13; pg = pg + 1) begin : level
        assign pins[pg] = (raw[pg] === 1'b0 || raw[pg] === 1'b1) ? raw[pg] : noise[pg];
    end endgenerate""")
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
        .peer(), .peer_start(1'b0), .peer_byte(8'd0), .own_start(), .share(), .o_valid(), .o_data(), .o_take(1'b0), .late());
    origami_mem mem (.clk(fclk), .en(m_en), .wr(m_wr), .addr(m_addr), .din(64'd0), .dout(mem_q));''')
    img = r.image
    num = sum(b << 8 * i for i, b in enumerate(img))
    st = num >> 8 & (1 << 184) - 1
    # some clocks in reset first: a reset that is active from time 0 has no edge, so registers would stay unknown
    v.append(f'    initial begin\n        #1 tick(3); rst_n = 1; #1;\n        slot.sheet.st = 184\'h{st:x}; slot.sheet.flags = 7\'h{img[0] >> 1:x};')
    v.append(f'        slot.sheet.so = {{8\'h{img[31]:x}, 6\'h{img[30] & 63:x}, 8\'h{img[29]:x}, 8\'h{img[28]:x}}};')
    v.append(f'        pin_q = 22\'h{(img[30] & 63) << 16 | img[29] << 8 | img[28]:x};')
    for k, w in enumerate(r.words): v.append(f"        mem.sram.i_SRAM_1P_behavioral_bm_bist.memory[{k}] = 64'h{w.encode():016x};")
    v.append('    end')
    v.append(f'''    task tick(input integer count); integer i;
        for (i = 0; i < count; i = i + 1) begin #{tick // 2} fclk = 1; #{tick // 2} fclk = 0; end
    endtask
    // One pass for each clock edge. It starts before the edge and can end after it, so the start is a separate event.
    reg start = 0; integer started = 0;
    always @(start) noise = $random;
    always @(posedge {clk}) start <= #{clock_ps - lead} ~start;
    always @(start) begin go = 1; tick(1); go = 0; tick({n + 5}); started = started + 1; end''')
    for p, val in (fixed or {}).items():
        if p in ports and p != 'rst':
            v.append(f'''    // {p} is a constant of the compiled program: the test bench must use the same value
    always @(posedge {clk}) if ({p} !== {val}) begin $display("{p} is %d, the program was made for {val}", {p}); $fatal(1); end''')
    v.append('endmodule\n`default_nettype wire\n')
    return '\n'.join(v)


def shell_wrapper(j, clock_hz, virtual_hz):
    """A module with the name and ports of a shell, with one sheet of the chip inside, or two for a program that is spread over two.
    j: a program made by `origami build`.

    The sheet runs at clock_hz with its own virtual clock, as on the chip and as host.start() sets it: free running, or from `ticks` or `lock_on` in j. The byte ports go through the sheet's
    links, used the way the host uses them. The bench's `clk` only times those transfers.

    One difference from the chip: here the pins have the program's starting levels from time 0. On the chip the uo pins are 0 from
    chip reset until the program's first commit (SPEC.md section 5), so a bench on this wrapper says nothing about that time.
    """
    from .host import divider, lock_settings, watch
    period, frac = divider(clock_hz, virtual_hz)
    half = round(5e11 / clock_hz)
    mode = "slot0.mode = 6'b000011;"
    levels = 'ui_in'
    if j.get('ticks'): mode = f"slot0.watch = 13'h{watch(j['ticks']):x}; slot0.mode = 6'b110101; slot0.step = 1;"
    if j.get('tick_edges') == 'rise' or j.get('clock_pin'):     # the port clk of the design is a pin
        pin = j.get('clock_pin') or j['ticks'][0]
        levels = '{' + ', '.join('clk' if i == int(pin[6]) else f'ui_in[{i}]' for i in reversed(range(5))) + '}'
    if j.get('tick_edges') == 'rise': mode = f"slot0.watch = 13'h{watch(j['ticks']):x}; slot0.mode = 6'b010101;"
    elif j.get('lock_on'):
        pins, edges, at = lock_settings(clock_hz, virtual_hz, j)
        mode = f"slot0.lock_at = 16'd{at}; slot0.lock_win = 8'hff; slot0.watch = 13'h{pins:x}; slot0.mode = 6'd{edges | 11};"
    sheets = j.get('sheets', [j]); ns = len(sheets); link_in, link_out = j.get('links', [0, 0])
    out_of = lambda img: (img[30] & 63) << 16 | img[29] << 8 | img[28]
    own = [x['own']['uio'] | x['own']['uo'] << 8 for x in sheets]
    first = 0                                   # the starting level of each pin, from the sheet that owns it
    for x, o in zip(sheets, own): first |= out_of(x['image']) & (o >> 8 << 16 | (o & 255) << 8 | o & 255)
    if ns == 1: first = out_of(sheets[0]['image'])
    slots, mem, start = [], [], []
    for s, x in enumerate(sheets):
        img = x['image']; num = sum(b << 8 * i for i, b in enumerate(img)); peer = ns - 1 - s
        slots.append(f"""    wire m_en{s}, m_wr{s}; wire [7:0] m_addr{s}; wire [63:0] mem_q{s};
    origami_slot slot{s} (.clk(fclk), .rst_n(rst_n), .h_addr(8'd15), .h_word({{56'd0, din}}), .h_mem_wr(1'b0), .h_mem_rd(1'b0), .h_inj(1'b0),
        .h_cfg_wr(1'b0), .h_push(push & 1'b{int(s == link_in)}), .h_pop(pop & 1'b{int(s == link_out)}), .levels(levels[{s}]), .peek(), .m_en(m_en{s}), .m_wr(m_wr{s}), .m_addr(m_addr{s}), .mem_q(mem_q{s}),
        .pins(pins), .staged(staged[{s}]), .commit(commit[{s}]), .own(own[{s}]), .src(), .x_valid(1'b0), .x_data(8'd0), .x_take(),
        .peer(), .peer_start(own_start[{peer}]), .peer_byte(share[{peer}]), .own_start(own_start[{s}]), .share(share[{s}]),
        .o_valid(o_valid[{s}]), .o_data(o_data[{s}]), .o_take(1'b0), .late(late[{s}]));
    origami_mem mem{s} (.clk(fclk), .en(m_en{s}), .wr(m_wr{s}), .addr(m_addr{s}), .din(64'd0), .dout(mem_q{s}));""")
        mem += [f"        mem{s}.sram.i_SRAM_1P_behavioral_bm_bist.memory[{k}] = 64'h{w};" for k, w in enumerate(x['words'])]
        start.append(f"""        slot{s}.sheet.st = 184'h{num >> 8 & (1 << 184) - 1:x}; slot{s}.sheet.flags = 7'h{img[0] >> 1:x};
        slot{s}.sheet.so = {{8'h{img[31]:x}, 6'h{img[30] & 63:x}, 8'h{img[29]:x}, 8'h{img[28]:x}}}; slot{s}.own = 14'h{own[s]:x};""")
    if ns == 2: start.append("        slot1.follow = 1; slot1.mode = 6'b000001;")
    nl = '\n'
    return f'''// Made by origami/wrap.py: the shell {j['name']} as a program on the chip, {ns} sheet{"s" if ns > 1 else ""}.
`timescale 1ps/1ps
`default_nettype none
module {j['name']} (
    input  wire clk, input wire rst, input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire [4:0] ui_in,
    output wire [5:0] uo_out, input wire [7:0] in_data, input wire in_valid, output wire in_ready,
    output wire [7:0] out_data, output wire out_valid, input wire out_ready
);
    reg fclk = 0; always #{half} fclk = ~fclk;
    reg rst_n = 0, push = 0, pop = 0, want_push = 0, want_pop = 0;
    reg [7:0] din = 0;
    reg [12:0] pin_m = 0, pins = 0;
    reg [21:0] pin_q = 0;
    wire [21:0] staged [0:{ns - 1}]; wire [13:0] own [0:{ns - 1}]; wire [{ns - 1}:0] commit, late, o_valid, own_start;
    wire [7:0] levels [0:{ns - 1}], share [0:{ns - 1}], o_data [0:{ns - 1}];
    always @(posedge fclk) begin pin_m <= {{{levels}, uio_in}}; pins <= pin_m; end
    integer b, n;
    always @(posedge fclk) if (rst_n) for (n = 0; n < {ns}; n = n + 1) if (commit[n]) begin
        for (b = 0; b < 8; b = b + 1) if (own[n][b]) begin pin_q[b] <= staged[n][b]; pin_q[8 + b] <= staged[n][8 + b]; end
        for (b = 0; b < 6; b = b + 1) if (own[n][8 + b]) pin_q[16 + b] <= staged[n][16 + b];
    end
    assign uio_out = pin_q[7:0], uio_oe = pin_q[15:8], uo_out = pin_q[21:16];
    // What a link has to offer is shown from the falling edge of the bench's clock on, so it stands still when that clock rises. Else a byte that comes in the same
    // instant is there for this module and not yet for the bench, and is lost between the two
    reg may_push = 0, may_pop = 0;
    always @(negedge clk or negedge rst_n) if (!rst_n) begin may_push <= 0; may_pop <= 0; end else begin
        may_push <= slot{link_in}.in_ready; may_pop <= o_valid[{link_out}];
        if (want_push | want_pop | push | pop) begin $display("still running: a transfer of the link, at the falling edge of the bench's clock"); $fatal(1); end
    end
    assign in_ready = may_push, out_valid = may_pop, out_data = o_data[{link_out}];

{nl.join(slots)}

    // bytes move at the bench's clock edges and reach the links one chip clock later
    always @(posedge clk) if (rst_n) begin
        if (in_valid && in_ready) begin din <= in_data; want_push = 1; end
        if (out_valid && out_ready) want_pop = 1;
    end
    always @(negedge fclk) begin push = want_push; pop = want_pop; want_push = 0; want_pop = 0; end

    // what the host does: program, starting state, starting pins, settings, run. rst resets the whole chip, so it starts the program again at any time
    initial begin #1;
        pin_q = 22'h{first:x};     // see the note on starting pins above
{nl.join(mem)}
    end
    always @(posedge rst) begin
        rst_n = 0;
        #1 pin_q = 22'h{first:x};
    end
    always @(negedge rst) begin
        @(negedge fclk) rst_n = 1;
        repeat (4) @(negedge fclk);     // the pins have passed the synchroniser, as they have long before a host starts a sheet
        #1;
{nl.join(start)}
        slot0.period = 16'd{period}; slot0.frac = 8'd{frac}; {mode}
    end
    always @(posedge fclk) if (rst_n && |late) begin $display("a pass was still running at a tick"); $fatal(1); end
endmodule
`default_nettype wire
'''
