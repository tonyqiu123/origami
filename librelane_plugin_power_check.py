"""
LibreLane plugin: the IR-drop report for a layout with IHP SRAM blocks. Ours, not part of the Tiny Tapeout example.

Why: since LibreLane 3.1.0, OpenROAD calls a power stripe over a LEF blockage of a block a short. The LEF of the IHP SRAMs has Metal4 blockages
between the VDD! and the VDDARRAY! pins, and the stripes of Project.ExtendPowerStripes must cross them. The real layout has no metal there, so this
is a false alarm. See https://github.com/TinyTapeout/ttihp-cmos5l-sram-example/issues/4, where others found the same.

What: src/config.json runs this step in place of OpenROAD.IRDropReport. It
  1. finds the Metal4 blockages between the two supply pins, and proves from the SRAM's GDS that they hold no Metal4. If one does, the flow stops;
  2. checks that it reads the GDS the right way: all metal of every supply pin of the LEF must be there;
  3. builds a scratch copy of the layout whose SRAM outline lacks exactly these blockages, and runs LibreLane's own report on it, unchanged.
A layout whose power is not connected still stops the flow. The LEF and GDS that are delivered, and that LVS, DRC and the precheck read, are the
PDK's own files.
"""
import os
import re

from librelane.logging import info
from librelane.state import DesignFormat, State
from librelane.steps import OpenROAD, Step, StepError

LAYER, GDS_LAYER = 'Metal4', 50                  # drawn metal is datatype 0, fill is 22
SUPPLY = ('VDD!', 'VDDARRAY!')


def lef_shapes(text):
    """[(where, layer, (x0, y0, x1, y1), line number)] of all rectangles, where is a pin name or 'OBS'."""
    out, where, layer = [], None, None
    for i, line in enumerate(text.splitlines()):
        w = line.split()
        if not w: continue
        if w[0] == 'PIN': where = w[1]
        elif w[0] == 'OBS': where = 'OBS'
        elif w[0] == 'LAYER': layer = w[1]
        elif w[0] == 'RECT' and where: out.append((where, layer, tuple(map(float, w[1:5])), i))
        elif w[0] == 'END' and len(w) > 1 and w[1] == where: where = None
    return out


def outline_without_empty_blockages(lef, gds, master):
    """The LEF text without the Metal4 blockages that lie between two supply pins of one column. ValueError if one of them holds metal."""
    import klayout.db as db
    text = open(lef, encoding='utf-8').read()
    shapes = [s for s in lef_shapes(text) if s[1] == LAYER]
    supply = [r for w, _, r, _ in shapes if w in SUPPLY]
    drop = []
    for where, _, (x0, y0, x1, y1), line in shapes:
        if where != 'OBS': continue
        over = [r for r in supply if r[0] < x1 and r[2] > x0]
        below, above = [r for r in over if r[3] <= y0], [r for r in over if r[1] >= y1]
        if any(a[0] == b[0] and a[2] == b[2] for a in below for b in above): drop.append((line, (x0, y0, x1, y1)))
    layout = db.Layout()
    layout.read(gds)
    cell = layout.cell(master)
    if cell is None: raise ValueError(f'{gds} has no cell {master}')
    metal = db.Region()
    for datatype in (0, 22):
        n = layout.find_layer(GDS_LAYER, datatype)
        if n is not None: metal.insert(cell.begin_shapes_rec(n))
    metal.merge()
    box = lambda r: db.Region(db.DBox(*r).to_itype(layout.dbu))
    for r in supply:
        if not (box(r) - metal).is_empty(): raise ValueError(f'the GDS has no metal at the supply pin {r}: wrong layer or wrong orientation')
    for _, r in drop:
        if not (box(r) & metal).is_empty(): raise ValueError(f'the blockage {r} holds {LAYER} in the GDS, so a stripe over it is a real short')
    if not drop: raise ValueError('no blockage found between two supply pins')
    gone = {line for line, _ in drop}
    return '\n'.join(l for i, l in enumerate(text.splitlines()) if i not in gone) + '\n', [r for _, r in drop], len(supply)


@Step.factory.register()
class IRDropReport(OpenROAD.IRDropReport):
    id = 'Project.IRDropReport'
    name = 'IR Drop Report, Empty SRAM Blockages Removed'

    def run(self, state_in, **kwargs):
        folder = os.path.abspath(self.step_dir)
        lefs = [str(self.config['TECH_LEFS'][k]) for k in self.config['TECH_LEFS']][:1]
        lefs += [str(p) for p in self.config['CELL_LEFS']] + [str(p) for p in self.config['PAD_LEFS'] or []]
        for master, macro in self.config['MACROS'].items():
            lef, gds = str(macro.lef[0]), str(macro.gds[0])
            try: text, gone, pins = outline_without_empty_blockages(lef, gds, master)
            except ValueError as e: raise StepError(f'{master}: {e}')
            path = os.path.join(folder, f'{master}.check_only.lef')
            with open(path, 'w', encoding='utf-8') as f: f.write(text)
            info(f'{master}: {len(gone)} {LAYER} blockages between supply pins hold no metal in the GDS ({pins} supply pin shapes found in it). Removed for this check only.')
            lefs.append(path)
        odb = os.path.join(folder, 'check_only.odb')
        script = os.path.join(folder, 'check_only.tcl')
        with open(script, 'w', encoding='utf-8') as f:
            f.write('\n'.join([f'read_lef {{{p}}}' for p in lefs] + [f'read_def {{{state_in[DesignFormat.DEF]}}}', f'write_db {{{odb}}}', 'exit', '']))
        self.run_subprocess([self.get_openroad_path(), '-exit', '-no_splash', script], log_to=os.path.join(folder, 'check_only.log'))
        return super().run(State(state_in, overrides={DesignFormat.ODB: type(state_in[DesignFormat.DEF])(odb)}, metrics=state_in.metrics), **kwargs)
