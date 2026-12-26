"""The program that failed in run 51987121311, three times: the wrapper as it is, with a line for each coincidence, and with levels that hold still at the bench's clock edge."""
import subprocess, sys
p = 'origami/wrap.py'; text = open(p).read()
SPY = """    time changed = 0; always @(out_valid) changed = $time;
    always @(posedge clk) begin : spy reg v; v = out_valid; #0 #0 if (changed == $time) $display("COINCIDENCE at %0d ps: out_valid became %b in the step of the bench's clock edge, want_pop %b", $time, out_valid, want_pop); end
"""
a = "    // bytes move at the bench's clock edges and reach the links one chip clock later\n"; assert text.count(a) == 1
b = "    assign in_ready = rst_n & slot{link_in}.in_ready;\n    assign out_valid = o_valid[{link_out}], out_data = o_data[{link_out}];\n"; assert text.count(b) == 1
STILL = """    reg may_push = 0, may_pop = 0;
    always @(negedge clk or negedge rst_n) if (!rst_n) begin may_push <= 0; may_pop <= 0; end else begin may_push <= slot{link_in}.in_ready; may_pop <= o_valid[{link_out}]; end
    assign in_ready = may_push, out_valid = may_pop, out_data = o_data[{link_out}];
"""
for what, new in (('as it is', text), ('with a line for each coincidence', text.replace(a, SPY + a)), ('still at the edge', text.replace(b, STILL)), ('still at the edge, with a line for each coincidence', text.replace(b, STILL).replace(a, SPY + a))):
    open(p, 'w').write(new)
    r = subprocess.run([sys.executable, 'test/pool/run.py', 'usb_receiver'], capture_output=True, text=True); print('##', what, '\n', r.stdout[:420], r.stderr[-300:], flush=True)
    log = open('test/pool/build/usb_receiver/test.log').read(); n = [x for x in log.split('\n') if 'COINCIDENCE' in x]; print('   coincidences', len(n), n[:6], flush=True)
