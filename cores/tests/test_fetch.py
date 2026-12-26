"""Tests of fetch.py without network."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fetch        # noqa: E402


def test_the_drawn_cores_come_after_the_others(tmp_path, monkeypatch):
    for name in ("pool", "own"):
        (tmp_path / f"{name}.json").write_text(json.dumps({"cores": [{"name": f"from_{name}"}]}))
    monkeypatch.setattr(fetch, "HERE", tmp_path)
    assert fetch.load_holdout() == [] and [c["name"] for c in fetch.load_all()] == ["from_pool", "from_own"]
    (tmp_path / "holdout.json").write_text(json.dumps({"cores": [{"name": "drawn"}]}))
    assert [c["name"] for c in fetch.load_all()] == ["from_pool", "from_own", "drawn"] and [c["name"] for c in fetch.load_pool()] == ["from_pool"]


def test_a_shell_with_a_pad_gets_the_model_of_it(tmp_path, monkeypatch):
    for name, text in (("with", "wire a; origami_pad p (.clk(clk), .pad(a));"), ("without", "// no origami_pad here\n/* origami_pad\n */ module m; endmodule")):
        (tmp_path / f"{name}.v").write_text(text)
    monkeypatch.setattr(fetch, "HERE", tmp_path)
    files = {name: [Path(f).name for f in fetch.compile_args({"ours": True, "shell": f"{name}.v", "sources": []})] for name in ("with", "without")}
    assert files == {"with": ["with.v", "pad.v"], "without": ["without.v"]} and fetch.PAD.name == "pad.v"
    assert not fetch.uses_pad({"shell": None})


def test_every_name_is_there_once():
    names = [c["name"] for c in fetch.load_all()]
    assert len(names) == len(set(names))
    assert all(c["protocol"] and (c["sources"] or c.get("ours")) for c in fetch.load_all())        # a core of ours is its own shell
