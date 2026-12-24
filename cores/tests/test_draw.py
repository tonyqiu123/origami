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


def test_names_are_compared_by_whole_parts():
    wrong = {
        "infrared": ["first", "direct", "direction", "irq_ctrl", "connect", "connector", "necessary", "firFilter", "FIRtop"],
        "can bus": ["scan", "scan_chain", "ScanIn", "SCANin", "cancel", "candidate"],
        "lin bus": ["line", "line_buffer", "linear", "link_layer", "pipeline", "inline"],
        "10base-t": ["tx", "tx_fifo", "mac", "mult_mac", "MacUnit", "method", "a100base", "x110base"],
        "ws2812": ["led", "led_driver", "LedBlink", "enabled", "rows28"],
        "sent protocol": ["sentinel", "presented", "absent", "essential"],
        "1-wire": ["wire", "wire_delay", "firewire", "two_wire", "raw1", "wirebond"],
        "ps2": ["keyboard", "mouse", "kbd", "chips2", "ps_ctrl"],
        "uart": ["quartus", "quarter_wave", "simpleuart"],
        "i2c": ["spi2cpu", "SPI2CPU", "axi2ctrl", "mii2cdc"],
        "i2s": ["spi2sram", "axi2s", "i2stream"],
        "spi": ["spin", "spike", "spiral", "inspire", "SpiralTop"],
        "usb": ["statusbit", "status_bit", "busbridge", "mux_busB"],
        "swd": ["passwd", "pswd"],
        "midi": ["humidity"],
        "jtag": ["datapath", "tape", "stap"],
        "dht11": ["width", "dhtml"],
        "mdio": ["smile", "transmit"],
    }
    for word, names in wrong.items():
        assert [n for n in names if draw.fits(n, draw.WORDS[word])] == [], word
    right = {
        "infrared": ["ir", "ir_decoder", "IRdecoder", "IRDecoder", "nec_rx", "rc5_rx", "rx_ir", "infrared_top"],
        "can bus": ["can", "can_top", "CAN_Controller", "CANtop", "myCan", "canbus_node", "canfd_tx"],
        "lin bus": ["lin", "lin_master", "LINMaster", "LinSlave"],
        "10base-t": ["eth_10base_t_tx", "eth10baset", "TENBASET_TxD", "ethernet_tx", "eth_frame", "ManchesterEncoder"],
        "ws2812": ["ws2812", "ws2812b_driver", "WS2812", "WS28xx", "neopixel_tx"],
        "sent protocol": ["sent", "sent_rx", "SENTdecoder"],
        "1-wire": ["onewire", "OneWire", "one_wire_rx", "axi_1wire_host", "sockit_owm", "w1_master", "DS18B20", "onewiremaster"],
        "ps2": ["ps2", "PS2Controller", "ps2kbd", "ps2_rx", "PS_2"],
        "uart": ["uart", "UARTtx", "UartTx", "uartlite", "myUart", "MyUARTTop", "tx_uart2"],
        "i2c": ["i2c", "I2C_Master", "i2cmaster", "iic_ctrl", "axi_i2c"],
        "i2s": ["i2s", "i2s_rx", "I2S_TX", "axis_i2s2"],
        "spi": ["spi", "SPI", "SPIMaster", "SPIslave", "SpiMaster", "spimaster", "spi_slave", "spi2cpu"],
        "usb": ["usb", "usb_dev", "usbcore", "fpga_usb", "USBdev"],
        "swd": ["swd", "swdio_ctrl", "SwdcapTop"],
        "midi": ["midi_in", "MidiOut"],
        "jtag": ["jtag_tap", "tap_controller", "TAPController", "jtaglet"],
        "dht11": ["dht11", "DHT11_Reader", "dht22"],
        "mdio": ["mdio_master", "smi_ctrl"],
    }
    for word, names in right.items():
        assert [n for n in names if not draw.fits(n, draw.WORDS[word])] == [], word


def test_the_marks_are_well_formed():
    marks = {mark for marks in draw.WORDS.values() for mark in marks}
    assert set(draw.SAFE) <= marks
    assert all(mark == mark.lower() for mark in marks | set(draw.PIECES))
    assert all(draw.fits(mark, [mark]) for mark in marks)
    gone = {"servo", "pwm", "quad", "quadrature", "enc", "led", "ultra", "sonic", "tx", "mac", "wire"}
    assert not gone & (marks | set(draw.WORDS))


def test_modules_on_one_line_are_kept_apart(tmp_path):
    (tmp_path / "a.v").write_text(
        "module a(input x); endmodule module b(input y); endmodule // module c;\n"
        'module d; initial $display("module e");\n'
        "/* module f; endmodule */ endmodule")
    found = draw.modules_of(tmp_path, ["a.v"])
    assert list(found) == ["a", "b", "d"] and "input y" not in found["a"][0][1]


def test_the_outer_module_is_taken_with_its_files(repo):
    core = draw.draw_from("1", ENTRY, pytest.fail)
    assert (core["top"], core["sources"], core["licence_file"]) == ("my_uart", ["rtl/top.v", "rtl/uart_tx.v"], "LICENSE")
    assert core["name"] == "my_uart_some_one" and not core["inout"]
    core = draw.draw_from("1", {**ENTRY, "words": ["spi", "uart"]}, pytest.fail)
    assert core["words"] == ["spi", "uart"] and core["fits"] == ["uart"]


def test_reasons_are_logged(repo, monkeypatch):
    lines = []
    log = lines.append
    monkeypatch.setattr(draw, "elaborate", lambda *a: "syntax error")
    assert draw.draw_from("1", ENTRY, log) is None
    assert lines == ["module my_uart: syntax error", "no module is left"]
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


def test_a_piece_of_a_core_is_not_drawn(repo, monkeypatch):
    lines = []
    (repo / "rtl/gen.v").write_text("module uart_baud_gen (input clk, output tick);\nendmodule\n")
    monkeypatch.setattr(draw.fetch, "git", lambda *a: "100644 x 0\tLICENSE\n100644 x 0\trtl/gen.v")
    assert draw.draw_from("1", ENTRY, lines.append) is None
    assert lines == ["module uart_baud_gen: a piece of a core, by its name", "no module is left"]


def test_a_uart_with_parity_is_no_piece():
    assert not draw.fits("uart_tx_parity", draw.PIECES) and draw.fits("uart_baud_gen", draw.PIECES)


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
    assert listed["words"]["spi"] == {"found": 20, "may_be_drawn": 10} and listed["words"]["usb"] == {"found": 0, "may_be_drawn": 0}
    assert set(listed["words"]) == set(draw.WORDS)
    script = hashlib.sha256(Path(draw.__file__).read_bytes()).hexdigest()
    assert listed["script"] == script
    monkeypatch.setattr(draw, "script_hash", lambda: "other code")      # recorded, and no reason to refuse
    with pytest.raises(SystemExit):
        draw.make_list()                                # only once
    monkeypatch.setattr(draw, "draw_from", lambda seed, entry, log: log("bad") if entry["id"] < 5 else {
        "top": "x", "id": entry["id"], "fits": ["spi"]})
    draw.make_draw("5", 3)
    result = json.loads(next((tmp_path / "draws").glob("draw_*.json")).read_text())
    want = [n for n in draw.order("5", [n for n in range(20) if n % 2], lambda n: n) if n >= 5][:3]
    assert [c["id"] for c in result["cores"]] == want
    assert result["script"] == "other code"
    assert result["by_word"]["spi"] == 3 and result["by_word"]["uart"] == 0
    assert all(r["words"] == ["uart", "spi"] and r["reason"] == "bad" for r in result["rejected"])
    with pytest.raises(SystemExit):
        draw.make_draw("5", 3)                          # a seed is drawn once
    monkeypatch.setattr(draw, "MAX_KB", 1)
    with pytest.raises(SystemExit):
        draw.make_draw("6", 3)                          # the rules have changed
