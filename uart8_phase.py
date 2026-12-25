"""Does the open UART uart8_hell03end give other bytes when rxd comes a few clocks later? The unchanged core in an ordinary simulator."""
import re, sys
sys.path[:0] = ['cores/bench', 'cores']
import fetch, planted, run
name = 'uart8_hell03end'
core = next(c for c in fetch.load_all() if c['name'] == name)
text = re.sub(rf'\bmodule\s+{name}\b', f'module {name}_inside', (fetch.HERE / core['shell']).read_text())
for late in [0, 1, 2, 3, 4, 6, 8, 11, 14, 18, 22, 26, 30, 34, 38, 42, 46, 50, 54, 57]:
    change = {} if not late else {'extra': f"reg [{late}:0] w = -1; always @(posedge clk) w <= {{w[{late - 1}:0], ui_in[0]}};", 'c_ui_in': f'{{ui_in[4:1], w[{late - 1}]}}'}
    folder = fetch.BUILD / 'sim' / 'phase' / str(late); folder.mkdir(parents=True, exist_ok=True)
    (folder / 'core.v').write_text(text); (folder / 'wrapper.v').write_text(planted.wrapper(name, change, {}))
    ok, why = run.judge(core, {'VARIANT': '0', 'LINK': '16', 'LOCK': '1'}, {}, folder / 'build', [folder / 'wrapper.v', folder / 'core.v', *(a for a in fetch.compile_args(core) if not a.endswith(core['shell']))])
    print(f'phase {late:2} clocks later:', 'passes' if ok else ' '.join(why.split())[:200], flush=True)
