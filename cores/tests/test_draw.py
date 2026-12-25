"""Tests of draw.py without network and without a simulator: GitHub, the beacon and Icarus Verilog are replaced."""
import hashlib
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import draw         # noqa: E402

# The protocols that had a checker or a model when the rules were made. Not read from the folder: the five drawn ones will have checkers later.
CHECKERS = {"can", "diff manchester", "ethernet", "i2c", "i2s", "jtag", "mdio", "nec", "onewire", "ps2", "quadrature", "servo", "spdif", "spi", "swd", "tm1637", "uart", "usb", "ws2812"}
UART = "module modbus_tx #(parameter N = 1) (input clk, output reg tx);\nendmodule\n"
TOP = """// module ghost (input a); endmodule
module my_modbus (
    input clk, output tx
);
    /* modbus_rx old (clk); */
    modbus_tx #(.N(2)) sender (.clk(clk), .tx(tx));
endmodule
module blink(input clk, output led); endmodule
module modbus_params; endmodule
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    files = {"rtl/top.v": TOP, "rtl/modbus_tx.v": UART, "sim/modbus_model.v": "module modbus_model(input a); endmodule", "LICENSE": "x",
             "tb_modbus.v": "module tb_modbus; endmodule"}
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


ENTRY = {"id": 7, "repository": "https://github.com/some-one/thing", "protocols": ["Modbus RTU"], "licence": "MIT", "left_out": None}


def test_the_order_is_the_hash_of_seed_and_id():
    ids = list(range(50))
    want = sorted(ids, key=lambda n: hashlib.sha256(f"2026:{n}".encode()).hexdigest())
    assert draw.order("2026", ids, lambda n: n) == want == draw.order("2026", ids[::-1], lambda n: n)
    assert draw.order("2027", ids, lambda n: n) != want


def test_names_are_compared_by_whole_parts():
    wrong = {
        "LIN": ["line", "line_buffer", "linear", "link_layer", "pipeline", "inline"],
        "MIDI": ["humidity", "midiphase"],
        "SENT": ["sentinel", "presented", "absent", "essential"],
        "DHT11 and DHT22": ["width", "dhtml"],
        "IrDA SIR": ["irdata", "irdaddr", "desired"],
        "UPDI": ["updir", "updisplay"],
        "E1 and T1": ["stage1", "test1", "re1", "e10", "t12"],
        "SSI encoder": ["mission", "ssid", "class_ssis"],
        "NES and SNES controller": ["nes", "nes_top", "nes_cpu", "lines_controller"],
        "HDMI CEC": ["cecil", "accec"],
        "DCC": ["dccm", "add_ccx"],
        "KNX": ["knxt"],
        "MIL-STD-1553": ["fifo_15530", "rom1553a2x"][:1],
        "DALI": ["dalign", "medalist"],
        "SpaceWire": ["spwm", "workspacewire"],
        "EnDat": ["en_data", "send_data", "ENDATA", "endatavalid", "enDataIn"],
        "BiSS": ["bi_ssd", "abiss"],
        "FlexRay": ["flex_array"],
        "Apple Desktop Bus": ["adbg", "readbus"],
    }
    for protocol, names in wrong.items():
        assert [n for n in names if draw.fits(n, draw.PROTOCOLS[protocol]["marks"])] == [], protocol
    right = {
        "LIN": ["lin", "lin_master", "LINMaster", "LinSlave"],
        "DMX512": ["dmx512", "DMX_receiver", "dmx_tx", "DMX512Rx"],
        "MIDI": ["midi_in", "MidiOut"],
        "Modbus RTU": ["modbus", "ModbusRTU", "ModBusSlave", "MODBUS_TOP", "modbusmaster", "modbus_rtu_slave"],
        "ISO 7816 smart card": ["iso7816_master", "Iso7816", "smartcard_if", "SmartCard", "smart_card_ctrl"],
        "IrDA SIR": ["irda", "sir_encoder", "IrDA", "irda_tx", "IrDA_Rx", "IRDA"],
        "RC-5": ["rc5_rx", "RC5Decoder"],
        "MIL-STD-1553": ["mil_std_1553_encoder", "mil1553", "bc_1553b", "decoder_1553"],
        "SSI encoder": ["ssi_master", "SSIMaster"],
        "NES and SNES controller": ["nes_controller", "NESController", "SnesController", "snes_pad_reader", "nes_gamepad"],
        "HDLC": ["hdlc", "HDLC_Tx", "hdlcframer"],
        "E1 and T1": ["e1_framer", "E1_rx", "t1_deframer", "G703_if"],
        "ARINC 429": ["arinc429_tx", "ARINC429", "arinc_rx", "a429_rx"],
        "SpaceWire": ["spacewire_codec", "SpaceWireLink", "spw_light"],
        "FlexRay": ["flexray_top", "FlexRay", "FlexRayNode"],
        "EnDat": ["endat_master", "EnDat", "EnDat22Master", "ENDAT_IF"],
        "Profibus": ["profibus_dp", "ProfiBus", "ProfibusSlave"],
        "DShot": ["dshot_tx", "DShot", "DShotEncoder", "dshot600"],
        "SAE J1850": ["j1850_vpw", "J1850"],
        "SENT": ["sent", "sent_rx", "SENTdecoder"],
        "DHT11 and DHT22": ["dht11", "DHT11_Reader", "dht22", "dht_driver"],
        "HX711": ["hx711", "HX711Reader"],
        "Joybus (N64 and GameCube controller)": ["n64_controller", "N64Controller", "joybus_host", "GameCubeRx"],
        "IRIG-B": ["irig_b_decoder", "IRIGB", "irigb_rx"],
        "BiSS": ["biss_master", "BissC", "biss_c_slave", "BiSS", "BiSS_C"],
    }
    for protocol, names in right.items():
        assert [n for n in names if not draw.fits(n, draw.PROTOCOLS[protocol]["marks"])] == [], protocol


def test_the_rules_are_well_formed():
    marks = {mark for rule in draw.PROTOCOLS.values() for mark in rule["marks"]}
    assert set(draw.SAFE) <= marks
    assert all(mark == mark.lower() for mark in marks | set(draw.PIECES)) and all(name == name.lower() for name in draw.OPENED)
    assert all(draw.fits(mark, [mark]) for mark in marks)
    assert all(set(rule) == {"words", "marks", "speed", "like"} and rule["words"] and rule["marks"] and rule["speed"] for rule in draw.PROTOCOLS.values())
    assert {rule["like"] for rule in draw.PROTOCOLS.values()} == {"UART", "Manchester", "SPI", None}
    assert len(draw.PROTOCOLS) > 3 * draw.COUNT and draw.CUTOFF < "2026-09-08" and len(set(draw.OPENED)) == len(draw.OPENED)
    for text in (rule["like"] and name for name, rule in draw.PROTOCOLS.items()):       # the text at the top names every one that is close to one we tried
        assert not text or text.split(" (")[0].removesuffix(" smart card").replace("SSI encoder", "SSI encoders").replace("NES and SNES controller", "NES and SNES") in draw.__doc__, text


def test_no_protocol_that_we_have_tried():
    tried = {core["protocol"].lower() for core in draw.fetch.load_pool() + draw.fetch.load_own()} | CHECKERS
    assert {"uart", "can", "infrared nec", "ethernet", "mdio"} <= tried
    marks = {mark for rule in draw.PROTOCOLS.values() for mark in rule["marks"]}
    for name in tried | {"rs232", "rs485", "smbus", "manch", "manchester", "ps2", "1wire", "onewire", "nec", "ir", "neopixel", "smi", "tap", "servo", "pwm", "quad", "led"}:
        assert name not in marks and name not in {p.lower() for p in draw.PROTOCOLS} and not any(name in rule["words"] for rule in draw.PROTOCOLS.values()), name


def test_modules_on_one_line_are_kept_apart(tmp_path):
    (tmp_path / "a.v").write_text(
        "module a(input x); endmodule module b(input y); endmodule // module c;\n"
        'module d; initial $display("module e");\n'
        "/* module f; endmodule */ endmodule")
    found = draw.modules_of(tmp_path, ["a.v"])
    assert list(found) == ["a", "b", "d"] and "input y" not in found["a"][0][1]


def test_the_outer_module_is_taken_with_its_files(repo):
    core = draw.draw_from("1", "Modbus RTU", ENTRY, pytest.fail)
    assert (core["top"], core["sources"], core["licence_file"]) == ("my_modbus", ["rtl/top.v", "rtl/modbus_tx.v"], "LICENSE")
    assert core["name"] == "my_modbus_some_one" and not core["inout"]
    assert (core["protocol"], core["speed"], core["like"], core["result"]) == ("Modbus RTU", "19.2 kbit/s", "UART", None)


def test_reasons_are_logged(repo, monkeypatch):
    lines = []
    log = lines.append
    monkeypatch.setattr(draw, "elaborate", lambda *a: "syntax error")
    assert draw.draw_from("1", "Modbus RTU", ENTRY, log) is None
    assert lines == ["module my_modbus: syntax error", "no module is left"]
    lines.clear()
    assert draw.draw_from("1", "MIDI", ENTRY, log) is None and lines == ["no module of the protocol among 4"]
    lines.clear()
    (repo / "rtl/copy").mkdir()
    (repo / "rtl/copy/modbus_tx.v").write_text(UART)
    monkeypatch.setattr(draw.fetch, "git", lambda *a: "\n".join(
        f"100644 x 0\t{n}" for n in ("COPYING", "a/top.v", "rtl/modbus_tx.v", "rtl/copy/modbus_tx.v")))
    (repo / "a").mkdir()
    (repo / "a/top.v").write_text(TOP)
    assert draw.draw_from("1", "Modbus RTU", ENTRY, log) is None and lines[0] == "module my_modbus: module modbus_tx is in 2 files"


def test_a_piece_of_a_core_is_not_drawn(repo, monkeypatch):
    lines = []
    (repo / "rtl/gen.v").write_text("module modbus_baud_gen (input clk, output tick);\nendmodule\n")
    monkeypatch.setattr(draw.fetch, "git", lambda *a: "100644 x 0\tLICENSE\n100644 x 0\trtl/gen.v")
    assert draw.draw_from("1", "Modbus RTU", ENTRY, lines.append) is None
    assert lines == ["module modbus_baud_gen: a piece of a core, by its name", "no module is left"]


def test_a_module_with_parity_is_no_piece():
    assert not draw.fits("lin_tx_parity", draw.PIECES) and draw.fits("lin_baud_gen", draw.PIECES) and draw.fits("modbusCrc", draw.PIECES)


def test_repository_rules():
    good = {"full_name": "a/b", "description": None, "license": {"spdx_id": "MIT"}, "size": 10}
    assert draw.repository_reason(good, set()) is None
    assert draw.repository_reason(good, {"a/b"}) == "already in pool.json"
    assert draw.repository_reason({**good, "license": None}, set()) == "licence: none"
    assert draw.repository_reason({**good, "license": {"spdx_id": "NOASSERTION"}}, set()) == "licence: NOASSERTION"
    assert draw.repository_reason({**good, "size": 10**6}, set()) == "size: 1000000 kB"
    assert draw.repository_reason({**good, "full_name": "PBing/USB"}, set()) == "one of us has opened it"


def test_a_long_search_is_split_by_date(monkeypatch):
    asked = []

    def ask(path, q, per_page, page):
        first, last = q.split("created:")[1].split("..")
        days = (draw.datetime.date.fromisoformat(last) - draw.datetime.date.fromisoformat(first)).days
        asked.append((first, last, page))
        return {"incomplete_results": False, "total_count": days, "items": [{"id": (first, page, n)} for n in range(min(100, days))]
                if (page - 1) * 100 < days else []}

    monkeypatch.setattr(draw, "ask", ask)
    found = draw.search("midi")
    assert len(found) >= 6000 and len({a[0] for a in asked}) > 6


def test_partial_results_do_not_go_on_for_ever(monkeypatch):
    monkeypatch.setattr(draw.time, "sleep", lambda s: None)
    monkeypatch.setattr(draw, "ask", lambda *a, **q: {"incomplete_results": True, "total_count": 5, "items": []})
    with pytest.raises(RuntimeError):
        draw.search("midi")


def answer(value):
    return io.BytesIO(json.dumps(value).encode())


def test_the_rounds_of_the_beacon():
    # Round 1000 as the beacon gave it. The time of a round follows from its number.
    assert draw.round_after(draw.GENESIS) == 1 and draw.round_after(draw.GENESIS + 1) == 2 and draw.round_after(draw.GENESIS + 30) == 2
    assert draw.round_after(draw.GENESIS + 999 * 30) == 1000


def test_the_seed_is_checked(monkeypatch):
    # Round 1000 of the beacon.
    real = {"round": 1000, "randomness": "a40d3e0e7e3c71f28b7da2fd339f47f0bcf10910309f5253d7c323ec8cea3212",
            "signature": "99bf96de133c3d3937293cfca10c8152b18ab2d034ccecf115658db324d2edc00a16a2044cd04a8a38e2a307e5ecff35"
                         "11315be8d282079faf24098f283e0ed2c199663b334d2e84c55c032fe469b212c5c2087ebb83a5b25155c3283f5b79ac"}
    monkeypatch.setattr(draw.urllib.request, "urlopen", lambda *a, **k: answer(real))
    assert draw.seed_of(1000) == real["randomness"]
    for wrong in ({"round": 1001}, {"randomness": "00" * 32}):
        monkeypatch.setattr(draw.urllib.request, "urlopen", lambda *a, **k: answer({**real, **wrong}))
        with pytest.raises(SystemExit):
            draw.seed_of(1000)

    def early(*a, **k):
        raise urllib.error.HTTPError("", 425, "Too Early", None, None)
    monkeypatch.setattr(draw.urllib.request, "urlopen", early)
    with pytest.raises(SystemExit, match="has not come yet"):
        draw.seed_of(1000)


@pytest.fixture
def listed(tmp_path, monkeypatch):
    """A list in which MIDI has 10 repositories that may be drawn, DALI has 5 of the same, KNX has 6, and nothing else has any."""
    monkeypatch.setattr(draw, "DRAWS", tmp_path / "draws")
    monkeypatch.setattr(draw.fetch, "load_pool", lambda: [])
    monkeypatch.setattr(draw, "icarus_version", lambda: "a version")
    monkeypatch.setattr(draw.time, "time", lambda: draw.GENESIS + 30_000)
    items = [{"id": n, "full_name": f"o/r{n}", "html_url": f"https://github.com/o/r{n}", "description": "", "size": 1,
              "license": {"spdx_id": "MIT"} if n % 2 else None} for n in range(32)]
    monkeypatch.setattr(draw, "search", lambda word: {"midi": items[:20], "dali": items[:10], "knx": items[20:]}.get(word, []))
    with pytest.raises(SystemExit):
        draw.make_draw()                                # no list yet
    draw.make_list()
    return tmp_path / "draws"


def test_the_list(listed):
    text = json.loads((listed / "candidates.json").read_text())
    assert len(text["repositories"]) == 32 and text["repositories"][1]["protocols"] == ["MIDI", "DALI"]
    assert text["protocols"]["MIDI"] == {"found": 20, "may_be_drawn": 10} and text["protocols"]["LIN"] == {"found": 0, "may_be_drawn": 0}
    assert set(text["protocols"]) == set(draw.PROTOCOLS)
    assert text["round"] == 1 + (30_000 + draw.LEAD) // 30 and text["round_comes"] == "2020-07-23 01:37:30 UTC"
    assert text["script"] == hashlib.sha256(Path(draw.__file__).read_bytes()).hexdigest()
    with pytest.raises(SystemExit):
        draw.make_list()                                # only once


def test_the_draw_takes_one_core_for_each_protocol(listed, monkeypatch):
    asked = []
    monkeypatch.setattr(draw, "COUNT", 2)
    rules = json.loads((listed / "candidates.json").read_text())
    rules["rules"] = draw.rules_hash()                  # COUNT is one of the rules
    (listed / "candidates.json").write_text(json.dumps(rules))
    monkeypatch.setattr(draw, "seed_of", lambda number: asked.append(number) or "5")
    monkeypatch.setattr(draw, "script_hash", lambda: "other code")      # recorded, and no reason to refuse
    monkeypatch.setattr(draw, "draw_from", lambda seed, protocol, entry, log: log("bad") if protocol == "KNX" or entry["id"] < 4 else {
        "top": "x", "id": entry["id"], "repository": entry["repository"], "protocol": protocol})
    draw.make_draw()
    result = json.loads((listed / "drawn.json").read_text())
    want = [p for p in draw.order("5", draw.PROTOCOLS, lambda name: name)]
    assert [turn["protocol"] for turn in result["protocols"]] == want[:len(result["protocols"])] and asked == [result["round"]] == [rules["round"]]
    assert {core["protocol"] for core in result["cores"]} == {"MIDI", "DALI"} and len({core["repository"] for core in result["cores"]}) == 2
    first, second = result["cores"]
    ids = {"MIDI": range(1, 20, 2), "DALI": range(1, 10, 2)}
    assert first["id"] == next(n for n in draw.order("5", ids[first["protocol"]], lambda n: n) if n >= 4)
    assert second["id"] == next(n for n in draw.order("5", ids[second["protocol"]], lambda n: n) if n >= 4 and n != first["id"])
    turns = {turn["protocol"]: turn for turn in result["protocols"]}
    if "KNX" in turns:                                  # it moves up, and every try is in the log
        assert turns["KNX"]["core"] is None and turns["KNX"]["tried"] == turns["KNX"]["may_be_drawn"] == 6
        assert sum(line["protocol"] == "KNX" for line in result["rejected"]) == 6
    assert all(turn["core"] is None and turn["tried"] == 0 for name, turn in turns.items() if name not in ("MIDI", "DALI", "KNX"))
    assert result["script"] == "other code"
    with pytest.raises(SystemExit):
        draw.make_draw()                                # there is one draw


def test_other_rules_make_the_list_invalid(listed, monkeypatch):
    monkeypatch.setattr(draw, "seed_of", lambda number: pytest.fail("asks for the seed"))
    monkeypatch.setattr(draw, "MAX_KB", 1)
    with pytest.raises(SystemExit, match="rules have changed"):
        draw.make_draw()
