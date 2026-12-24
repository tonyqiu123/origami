"""Tests of draw.py without network and without a simulator: GitHub and Icarus Verilog are replaced."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import draw         # noqa: E402

UART = "module uart_tx #(parameter N = 1) (input clk, output reg tx);\nendmodule\n"
TOP = """// module ghost (input a); endmodule
module my_uart (
    input clk, output tx
);
    /* uart_rx old (clk); */
    uart_tx #(.N(2)) sender (.clk(clk), .tx(tx));
endmodule
module blink(input clk, output led); endmodule
module uart_params; endmodule
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    files = {"rtl/top.v": TOP, "rtl/uart_tx.v": UART, "sim/uart_model.v": "module uart_model(input a); endmodule", "LICENSE": "x",
             "tb_uart.v": "module tb_uart; endmodule"}
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    monkeypatch.setattr(draw, "ask", lambda path, **q: [{"sha": "0" * 40}])
    monkeypatch.setattr(draw.fetch, "fetch", lambda core: None)
    monkeypatch.setattr(draw.fetch, "repo_dir", lambda core: tmp_path)
    monkeypatch.setattr(draw.fetch, "git", lambda *a: "\n".join(f"100644 x 0\t{name}" for name in sorted(files)))
    monkeypatch.setattr(draw.fetch, "check", lambda core: None)
    monkeypatch.setattr(draw, "elaborate", lambda *a: None)
    return tmp_path


ENTRY = {"id": 7, "repository": "https://github.com/some-one/thing", "words": ["uart"], "licence": "MIT", "left_out": None}


def test_the_order_is_the_hash_of_seed_and_id():
    ids = list(range(50))
    want = sorted(ids, key=lambda n: hashlib.sha256(f"2026:{n}".encode()).hexdigest())
    assert draw.order("2026", ids, lambda n: n) == want == draw.order("2026", ids[::-1], lambda n: n)
    assert draw.order("2027", ids, lambda n: n) != want


def test_the_outer_module_is_taken_with_its_files(repo):
    core = draw.draw_from("1", ENTRY, lambda *a, **k: pytest.fail(str(a)))
    assert (core["top"], core["sources"], core["licence_file"]) == ("my_uart", ["rtl/top.v", "rtl/uart_tx.v"], "LICENSE")
    assert core["name"] == "my_uart_some_one" and not core["inout"]


def test_reasons_are_logged(repo, monkeypatch):
    lines = []
    log = lambda reason, again=False: lines.append(reason)      # noqa: E731
    monkeypatch.setattr(draw, "elaborate", lambda *a: "syntax error")
    assert draw.draw_from("1", ENTRY, log) is None
    assert lines == ["module my_uart: syntax error", "no module elaborates"]
    lines.clear()
    assert draw.draw_from("1", {**ENTRY, "words": ["midi"]}, log) is None and lines == ["no module of a protocol among 4"]
    lines.clear()
    (repo / "rtl/copy").mkdir()
    (repo / "rtl/copy/uart_tx.v").write_text(UART)
    monkeypatch.setattr(draw.fetch, "git", lambda *a: "\n".join(
        f"100644 x 0\t{n}" for n in ("COPYING", "a/top.v", "rtl/uart_tx.v", "rtl/copy/uart_tx.v")))
    (repo / "a").mkdir()
    (repo / "a/top.v").write_text(TOP)
    assert draw.draw_from("1", ENTRY, log) is None and lines[0] == "module my_uart: module uart_tx is in 2 files"


def test_repository_rules():
    good = {"full_name": "a/b", "description": None, "license": {"spdx_id": "MIT"}, "size": 10}
    assert draw.repository_reason(good, set()) is None
    assert draw.repository_reason(good, {"a/b"}) == "already in pool.json"
    assert draw.repository_reason({**good, "license": None}, set()) == "licence: none"
    assert draw.repository_reason({**good, "license": {"spdx_id": "NOASSERTION"}}, set()) == "licence: NOASSERTION"
    assert draw.repository_reason({**good, "size": 10**6}, set()) == "size: 1000000 kB"
    assert draw.repository_reason({**good, "description": "For the Jane Street contest"}, set()) == "an entry to the same competition"


def test_a_long_search_is_split_by_date(monkeypatch):
    asked = []

    def ask(path, q, per_page, page):
        first, last = q.split("created:")[1].split("..")
        days = (draw.datetime.date.fromisoformat(last) - draw.datetime.date.fromisoformat(first)).days
        asked.append((first, last, page))
        return {"incomplete_results": False, "total_count": days, "items": [{"id": (first, page, n)} for n in range(min(100, days))]
                if (page - 1) * 100 < days else []}

    monkeypatch.setattr(draw, "ask", ask)
    found = draw.search("uart")
    assert len(found) >= 6000 and len({a[0] for a in asked}) > 6


def test_partial_results_do_not_go_on_for_ever(monkeypatch):
    monkeypatch.setattr(draw.time, "sleep", lambda s: None)
    monkeypatch.setattr(draw, "ask", lambda *a, **q: {"incomplete_results": True, "total_count": 5, "items": []})
    with pytest.raises(RuntimeError):
        draw.search("uart")


def test_list_then_draw(tmp_path, monkeypatch):
    monkeypatch.setattr(draw, "DRAWS", tmp_path / "draws")
    monkeypatch.setattr(draw.fetch, "load_pool", lambda: [])
    monkeypatch.setattr(draw, "icarus_version", lambda: "a version")
    items = [{"id": n, "full_name": f"o/r{n}", "html_url": f"https://github.com/o/r{n}", "description": "", "size": 1,
              "license": {"spdx_id": "MIT"} if n % 2 else None} for n in range(20)]
    monkeypatch.setattr(draw, "search", lambda word: items if word in ("uart", "spi") else [])
    with pytest.raises(SystemExit):
        draw.make_draw("5", 3)                          # no list yet
    draw.make_list()
    listed = json.loads((tmp_path / "draws/candidates.json").read_text())
    assert len(listed["repositories"]) == 20 and listed["repositories"][1]["words"] == ["uart", "spi"]
    with pytest.raises(SystemExit):
        draw.make_list()                                # only once
    monkeypatch.setattr(draw, "draw_from", lambda seed, entry, log: log("bad") if entry["id"] < 5 else {"top": "x", "id": entry["id"]})
    draw.make_draw("5", 3)
    result = json.loads(next((tmp_path / "draws").glob("draw_*.json")).read_text())
    want = [n for n in draw.order("5", [n for n in range(20) if n % 2], lambda n: n) if n >= 5][:3]
    assert [c["id"] for c in result["cores"]] == want
    with pytest.raises(SystemExit):
        draw.make_draw("5", 3)                          # a seed is drawn once
    monkeypatch.setattr(draw, "MAX_KB", 1)
    with pytest.raises(SystemExit):
        draw.make_draw("6", 3)                          # the rules have changed
