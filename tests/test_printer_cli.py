import csv
import json
from pathlib import Path
from subprocess import CompletedProcess
import pytest
from PIL import Image
from src.printer_cli import main, send_to_d110, verify_loaded_paper
from src.renderer import get_paper_profile


def test_send_to_d110_succeeds_only_with_completion_marker(monkeypatch, tmp_path: Path):
    def fake_run(cmd, capture_output, text, env):
        assert "-vv" in cmd
        assert "print" in cmd
        assert env.get("NO_COLOR") == "1"
        return CompletedProcess(cmd, 0, stdout="Starting print job\nPrint job completed\n", stderr="")

    monkeypatch.setattr("src.printer_cli.subprocess.run", fake_run)
    ok, detail = send_to_d110(tmp_path / "1.png", density=3)
    assert ok is True
    assert detail == "OK"


def test_send_to_d110_rejects_silent_zero_exit_failure(monkeypatch, tmp_path: Path):
    def fake_run(cmd, capture_output, text, env):
        return CompletedProcess(
            cmd,
            0,
            stdout="Starting print job\nDEBUG | Failed to find device d110\n",
            stderr="",
        )

    monkeypatch.setattr("src.printer_cli.subprocess.run", fake_run)
    ok, detail = send_to_d110(tmp_path / "1.png", density=3)
    assert ok is False
    assert "Failed to find device d110" in detail


def test_send_to_d110_preserves_stdout_when_stderr_has_warning(monkeypatch, tmp_path: Path):
    def fake_run(cmd, capture_output, text, env):
        assert env.get("PYTHONWARNINGS") == "ignore::FutureWarning"
        return CompletedProcess(
            cmd,
            0,
            stdout="Starting print job\nDEBUG | Failed to find device d110\n",
            stderr="FutureWarning: BLEDevice.metadata is deprecated\n",
        )

    monkeypatch.setattr("src.printer_cli.subprocess.run", fake_run)
    ok, detail = send_to_d110(tmp_path / "1.png", density=3)
    assert ok is False
    assert "Failed to find device d110" in detail


def test_cli_dry_run_defaults_to_cable_flag_paper(tmp_path: Path):
    csv_path = tmp_path / "mini.csv"
    csv_path.write_text("id,qr_payload,label_text\n1,GEM-26-0001,GEM-26-0001\n", encoding="utf-8")
    out_dir = tmp_path / "preview"

    main(["--input", str(csv_path), "--out", str(out_dir), "--dry-run"])

    out_png = out_dir / "1.png"
    assert out_png.exists()
    with Image.open(out_png) as img:
        assert img.mode == "1"
        assert img.size == (96, 592)


def test_cli_uses_active_paper_config_and_paper_flag_overrides(tmp_path: Path):
    csv_path = tmp_path / "mini.csv"
    csv_path.write_text("id,qr_payload,label_text\n1,GEM-26-0001,GEM-26-0001\n", encoding="utf-8")
    cfg_path = tmp_path / "active_paper.json"
    cfg_path.write_text(json.dumps({"ACTIVE_PAPER_SKU": "12x40-WHITE"}), encoding="utf-8")

    out_cfg = tmp_path / "from_cfg"
    main(["--input", str(csv_path), "--out", str(out_cfg), "--paper-config", str(cfg_path), "--dry-run"])
    with Image.open(out_cfg / "1.png") as img:
        assert img.mode == "1"
        assert img.size == (96, 320)

    out_override = tmp_path / "from_flag"
    main([
        "--input", str(csv_path),
        "--out", str(out_override),
        "--paper-config", str(cfg_path),
        "--paper", "12x30-WHITE",
        "--dry-run",
    ])
    with Image.open(out_override / "1.png") as img:
        assert img.mode == "1"
        assert img.size == (96, 240)


def test_cli_two_up_dry_run_pairs_ten_rows_into_five_pngs(tmp_path: Path):
    rows = ["id,qr_payload,label_text"] + [
        f"{i},GEM-26-{i:04d},GEM-26-{i:04d}" for i in range(1, 11)
    ]
    csv_path = tmp_path / "batch10.csv"
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    out_dir = tmp_path / "preview_2up"

    main(["--input", str(csv_path), "--out", str(out_dir), "--two-up", "--dry-run"])

    pngs = sorted(out_dir.glob("*.png"))
    assert len(pngs) == 5
    for p in pngs:
        with Image.open(p) as img:
            assert img.mode == "1"
            assert img.size == (96, 592)


def test_cli_two_up_audit_log_per_id_and_resume_with_odd_row(monkeypatch, tmp_path: Path):
    csv_path = tmp_path / "three.csv"
    csv_path.write_text(
        "id,qr_payload,label_text\n"
        "1,GEM-26-0001,GEM-26-0001\n"
        "2,GEM-26-0002,GEM-26-0002\n"
        "3,GEM-26-0003,GEM-26-0003\n",
        encoding="utf-8",
    )
    audit_log = tmp_path / "audit.csv"
    out_dir = tmp_path / "preview"

    # Run 1: physical label 1 (IDs 1 & 2) succeeds; physical label 2 (ID 3) fails
    attempts = []

    def fake_send_run1(png_path: Path, density: int):
        attempts.append(png_path.name)
        if len(attempts) == 1:
            return True, "OK"
        return False, "Paper out"

    monkeypatch.setattr("src.printer_cli.send_to_d110", fake_send_run1)
    monkeypatch.setattr("src.printer_cli.time.sleep", lambda _: None)
    main(["--input", str(csv_path), "--log", str(audit_log), "--out", str(out_dir), "--two-up"])

    assert attempts == ["label_1_1-2.png", "label_2_3.png"]
    with open(audit_log, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [(r["id"], r["status"], r["physical_label_index"], r["slot"]) for r in rows] == [
        ("1", "OK", "1", "A"),
        ("2", "OK", "1", "B"),
        ("3", "ERROR", "2", "A"),
    ]

    # Run 2 (resume): IDs 1 & 2 skipped; only odd trailing ID 3 printed in slot A (Block B blank)
    attempts_run2 = []

    def fake_send_run2(png_path: Path, density: int):
        attempts_run2.append(png_path.name)
        return True, "OK"

    monkeypatch.setattr("src.printer_cli.send_to_d110", fake_send_run2)
    main(["--input", str(csv_path), "--log", str(audit_log), "--out", str(out_dir), "--two-up"])

    assert attempts_run2 == ["label_3_3.png"]
    with open(audit_log, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows[-1]["id"] == "3"
    assert rows[-1]["status"] == "OK"
    assert rows[-1]["physical_label_index"] == "3"
    assert rows[-1]["slot"] == "A"

    # Run 3 (idempotency): all 3 IDs already OK -> 0 prints
    attempts_run3 = []
    monkeypatch.setattr("src.printer_cli.send_to_d110", lambda p, d: (attempts_run3.append(p) or (True, "OK")))
    main(["--input", str(csv_path), "--log", str(audit_log), "--out", str(out_dir), "--two-up"])
    assert attempts_run3 == []


def test_verify_loaded_paper_rfid_matching_and_mismatch(monkeypatch):
    flag_profile = get_paper_profile("T12.5*74+35-60WHITE")

    ok, msg = verify_loaded_paper(
        {"barcode": "T12.5*74+35-60WHITE", "serial": "SN123", "used_len": 10, "total_len": 60, "type": 1},
        flag_profile,
    )
    assert ok is True
    assert "remaining=50" in msg

    # Real NIIMBOT D110 hardware calibration: 60-label cable flag roll reports total_len=72 (+20% RFID buffer)
    ok, msg = verify_loaded_paper(
        {"barcode": "092323006", "serial": "PX0HA30510001609", "used_len": 29, "total_len": 72, "type": 1},
        flag_profile,
    )
    assert ok is True
    assert "remaining=43" in msg

    ok, msg = verify_loaded_paper(
        {"barcode": "12x30-WHITE", "serial": "SN999", "used_len": 5, "total_len": 210, "type": 1},
        flag_profile,
    )
    assert ok is False
    assert "Roll capacity mismatch" in msg

    ok, msg = verify_loaded_paper(None, flag_profile)
    assert ok is False


def test_resilient_get_print_status_handles_short_packet():
    import asyncio
    from types import SimpleNamespace
    from src.printer_cli import _parse_print_status_packet

    # Short (<4 byte) or None packet must not raise struct.error
    assert _parse_print_status_packet(None) is None
    assert _parse_print_status_packet(SimpleNamespace(data=b"\x01\x02")) is None
    assert _parse_print_status_packet(SimpleNamespace(data=b"\x00\x01\x64\x00")) == {
        "page": 1,
        "progress1": 100,
        "progress2": 0,
    }


def test_d110_session_auto_reconnects_on_transient_error(monkeypatch, tmp_path: Path):
    from src.printer_cli import D110Session

    png_path = tmp_path / "label.png"
    Image.new("1", (96, 592), 1).save(png_path)

    events: list[str] = []

    class FakePrinter:
        def __init__(self):
            self.calls = 0

        async def connect(self):
            events.append("connect")
            return True

        async def disconnect(self):
            events.append("disconnect")

        async def print_image(self, image, density=3, quantity=1, vertical_offset=0, horizontal_offset=0):
            self.calls += 1
            events.append(f"print_{self.calls}")
            if self.calls < 3:
                raise RuntimeError("unpack requires a buffer of 4 bytes")

        async def heartbeat(self):
            return {"closing_state": 0, "power_level": 3, "paper_state": 0, "rfid_read_state": 0}

        async def get_rfid(self):
            return {"used_len": 10, "total_len": 60}

    fake_printer = FakePrinter()

    async def fake_find_device(model):
        events.append("find_device")
        return type("Dev", (), {"name": "D110-TEST", "address": "AA:BB:CC"})()

    sleep_calls = []

    async def fake_sleep(sec):
        sleep_calls.append(sec)

    monkeypatch.setattr("src.printer_cli._find_d110_device", fake_find_device)
    monkeypatch.setattr("src.printer_cli._create_printer_client", lambda dev: fake_printer)
    monkeypatch.setattr("src.printer_cli.asyncio.sleep", fake_sleep)

    session = D110Session(max_retries=3, retry_delay=1.0)
    try:
        ok, refill, detail = session.print_png(png_path, density=3)
    finally:
        session.close()

    assert ok is True
    assert refill is False
    assert detail == "OK"
    assert fake_printer.calls == 3
    assert sleep_calls == [1.0, 2.0]


def test_d110_session_halts_immediately_when_refill_needed(monkeypatch, tmp_path: Path):
    from src.printer_cli import D110Session

    png_path = tmp_path / "label.png"
    Image.new("1", (96, 592), 1).save(png_path)

    class FakePrinter:
        def __init__(self):
            self.calls = 0

        async def connect(self):
            return True

        async def disconnect(self):
            pass

        async def print_image(self, image, density=3, quantity=1, vertical_offset=0, horizontal_offset=0):
            self.calls += 1
            raise RuntimeError("Print failed")

        async def heartbeat(self):
            return {"closing_state": 0, "power_level": 3, "paper_state": 1, "rfid_read_state": 0}

        async def get_rfid(self):
            return {"used_len": 60, "total_len": 72}

    fake_printer = FakePrinter()
    monkeypatch.setattr(
        "src.printer_cli._find_d110_device",
        lambda model: _async_val(type("Dev", (), {"name": "D110-TEST", "address": "AA:BB:CC"})()),
    )
    monkeypatch.setattr("src.printer_cli._create_printer_client", lambda dev: fake_printer)

    session = D110Session(max_retries=5, retry_delay=1.0)
    try:
        ok, refill, detail = session.print_png(png_path, density=3)
    finally:
        session.close()

    assert ok is False
    assert refill is True
    assert "Out of paper" in detail
    assert fake_printer.calls == 1


async def _async_val(val):
    return val
    assert "No RFID roll detected" in msg

    # Verify CLI --check-paper exits cleanly on match and exits(1) on mismatch
    monkeypatch.setattr(
        "src.printer_cli.query_d110_rfid",
        lambda model="d110": {"barcode": "T12.5*74+35-60WHITE", "serial": "S1", "used_len": 0, "total_len": 60, "type": 1},
    )
    main(["--check-paper"])

    monkeypatch.setattr(
        "src.printer_cli.query_d110_rfid",
        lambda model="d110": {"barcode": "12x30-WHITE", "serial": "S2", "used_len": 0, "total_len": 210, "type": 1},
    )
    with pytest.raises(SystemExit) as exc_info:
        main(["--check-paper"])
    assert exc_info.value.code == 1
