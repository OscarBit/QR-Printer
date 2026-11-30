import argparse
import asyncio
import csv
import os
import subprocess
import sys
import time
from pathlib import Path
from src.renderer import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_PAPER_SKU,
    PAPER_PROFILES,
    LabelSpec,
    PaperProfile,
    get_paper_profile,
    load_active_paper_sku,
    render_label_png,
    render_two_up_label_png,
)

AUDIT_LOG_HEADERS = [
    "timestamp",
    "id",
    "qr_payload",
    "status",
    "detail",
    "physical_label_index",
    "slot",
]


def load_completed_ids(audit_log: Path) -> set[str]:
    if not audit_log.exists():
        return set()
    with open(audit_log, "r", encoding="utf-8") as f:
        return {
            row["id"]
            for row in csv.DictReader(f)
            if row.get("status") == "OK"
        }


def get_next_physical_label_index(audit_log: Path) -> int:
    """Return the next 1-based physical_label_index based on existing audit log entries."""
    if not audit_log.exists():
        return 1
    max_idx = 0
    with open(audit_log, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            raw = (row.get("physical_label_index") or "").strip()
            if raw.isdigit():
                max_idx = max(max_idx, int(raw))
    return max_idx + 1


def verify_loaded_paper(rfid_info: dict | None, expected: PaperProfile) -> tuple[bool, str]:
    """
    Validate RFID metadata returned by NiimPrintX PrinterClient.get_rfid()
    against the expected PaperProfile.
    """
    if not rfid_info:
        return (
            False,
            f"No RFID roll detected in D110 (expected {expected.sku}).",
        )

    barcode = str(rfid_info.get("barcode") or "").strip()
    serial = str(rfid_info.get("serial") or "").strip()
    total_len = int(rfid_info.get("total_len") or 0)
    used_len = int(rfid_info.get("used_len") or 0)
    label_type = rfid_info.get("type")
    remaining = max(total_len - used_len, 0) if total_len else None

    summary = (
        f"barcode={barcode or 'N/A'}, serial={serial or 'N/A'}, "
        f"used={used_len}/{total_len} (remaining={remaining if remaining is not None else 'N/A'}), "
        f"type={label_type}"
    )

    if total_len > 0 and remaining == 0:
        return False, f"Loaded roll is empty ({summary})."

    if expected.labels_per_roll > 0 and total_len > 0:
        # NIIMBOT RFID chips commonly program up to +25% overage buffer above nominal roll count
        # (e.g. a 60-label T12.5*74+35-60WHITE roll reports total_len=72 on the RFID tag).
        max_expected = int(round(expected.labels_per_roll * 1.25))
        if not (expected.labels_per_roll <= total_len <= max_expected):
            return (
                False,
                f"Roll capacity mismatch for {expected.sku}: loaded roll has {total_len} labels, "
                f"expected {expected.labels_per_roll}-{max_expected} ({summary}).",
            )

    return True, f"Verified loaded roll matches {expected.sku} ({summary})."


async def _query_d110_rfid_async(model: str = "d110") -> dict | None:
    from NiimPrintX.nimmy.bluetooth import find_device
    from NiimPrintX.nimmy.printer import PrinterClient

    device = await find_device(model)
    printer = PrinterClient(device)
    try:
        if not await printer.connect():
            raise RuntimeError(f"Failed to connect to {device.name}")
        return await printer.get_rfid()
    finally:
        await printer.disconnect()


def query_d110_rfid(model: str = "d110") -> dict | None:
    """Query the loaded paper roll RFID tag from the NIIMBOT D110 via NiimPrintX."""
    return asyncio.run(_query_d110_rfid_async(model))


def check_loaded_paper(expected: PaperProfile, model: str = "d110") -> tuple[bool, str]:
    """Run a live BLE RFID pre-flight check against the active paper profile."""
    try:
        rfid_info = query_d110_rfid(model=model)
    except Exception as exc:
        return False, f"BLE RFID check failed: {exc}"
    return verify_loaded_paper(rfid_info, expected)


def send_to_d110(png_path: Path, density: int) -> tuple[bool, str]:
    """Dispatch pre-rendered 96px 1-bit PNG to NIIMBOT D110 via NiimPrintX CLI."""
    cmd = [
        sys.executable, "-m", "NiimPrintX.cli", "-vv", "print",
        "-m", "d110",
        "-d", str(density),
        "-n", "1",
        "-r", "0",
        "-i", str(png_path),
    ]
    env = {**os.environ, "NO_COLOR": "1", "PYTHONWARNINGS": "ignore::FutureWarning"}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    # NiimPrintX CLI catches BLE exceptions and may still exit with code 0;
    # require explicit completion marker before reporting OK.
    if proc.returncode == 0 and "Print job completed" in stdout:
        return True, "OK"
    combined = " | ".join(part for part in (stdout.strip(), stderr.strip()) if part) or "Unknown BLE error"
    combined = combined.replace("\n", " ")
    return False, combined


def _load_pending_rows(input_csv: Path, completed: set[str]) -> list[tuple[str, str, str]]:
    """Read CSV rows, skipping any IDs already recorded as OK in the audit log."""
    pending: list[tuple[str, str, str]] = []
    with open(input_csv, "r", encoding="utf-8") as f_in:
        for row in csv.DictReader(f_in):
            item_id = row["id"].strip()
            payload = row["qr_payload"].strip()
            label_text = row.get("label_text", payload).strip()

            if item_id in completed:
                print(f"[SKIP] id={item_id} already printed.")
                continue
            pending.append((item_id, payload, label_text))
    return pending


def run_batch(
    input_csv: Path,
    audit_log: Path,
    preview_dir: Path,
    spec: LabelSpec,
    density: int,
    dry_run: bool,
    limit: int | None,
    two_up: bool = False,
) -> None:
    if two_up and spec.effective_layout != "flag_dual":
        raise ValueError(
            f"--two-up requires a dual-block paper profile (e.g. {DEFAULT_PAPER_SKU}); "
            f"got '{spec.paper.sku}' (layout={spec.effective_layout})."
        )

    completed = set() if dry_run else load_completed_ids(audit_log)
    pending = _load_pending_rows(input_csv, completed)
    write_header = not dry_run and not audit_log.exists()
    phys_idx = 1 if dry_run else get_next_physical_label_index(audit_log)

    if not dry_run:
        audit_log.parent.mkdir(parents=True, exist_ok=True)

    log_file = open(audit_log, "a", newline="", encoding="utf-8") if not dry_run else None
    log_writer = csv.writer(log_file) if log_file else None
    if write_header and log_writer:
        log_writer.writerow(AUDIT_LOG_HEADERS)

    processed = 0
    try:
        if two_up:
            for i in range(0, len(pending), 2):
                if limit is not None and processed >= limit:
                    break

                row_a = pending[i]
                row_b = pending[i + 1] if i + 1 < len(pending) else None

                id_a, payload_a, text_a = row_a
                if row_b is not None:
                    id_b, payload_b, text_b = row_b
                    out_png = preview_dir / f"label_{phys_idx}_{id_a}-{id_b}.png"
                    slot_b = (payload_b, text_b)
                else:
                    id_b, payload_b = None, None
                    out_png = preview_dir / f"label_{phys_idx}_{id_a}.png"
                    slot_b = None

                render_two_up_label_png((payload_a, text_a), slot_b, out_png, spec)

                if dry_run:
                    b_desc = payload_b if payload_b is not None else "BLANK"
                    print(f"[DRY-RUN][2-UP] Label #{phys_idx} -> {out_png} (A={payload_a}, B={b_desc})")
                    processed += 1
                    phys_idx += 1
                    continue

                ok, detail = send_to_d110(out_png, density)
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                status = "OK" if ok else "ERROR"
                err_cell = "" if ok else detail

                log_writer.writerow([ts, id_a, payload_a, status, err_cell, phys_idx, "A"])
                if row_b is not None:
                    log_writer.writerow([ts, id_b, payload_b, status, err_cell, phys_idx, "B"])
                log_file.flush()

                if ok:
                    b_desc = f"B={id_b}({payload_b})" if row_b is not None else "B=BLANK"
                    print(f"[PRINTED][2-UP] Label #{phys_idx}: A={id_a}({payload_a}), {b_desc}")
                    processed += 1
                    phys_idx += 1
                    time.sleep(0.4)
                else:
                    print(f"[HALTED][2-UP] Label #{phys_idx} (id={id_a}) failed: {detail}")
                    break
        else:
            for item_id, payload, label_text in pending:
                if limit is not None and processed >= limit:
                    break

                out_png = preview_dir / f"{item_id}.png"
                render_label_png(payload, label_text, out_png, spec)

                if dry_run:
                    print(f"[DRY-RUN] Rendered {out_png} (payload={payload})")
                    processed += 1
                    phys_idx += 1
                    continue

                ok, detail = send_to_d110(out_png, density)
                ts = time.strftime("%Y-%m-%d %H:%M:%S")
                if ok:
                    log_writer.writerow([ts, item_id, payload, "OK", "", phys_idx, "A"])
                    log_file.flush()
                    print(f"[PRINTED] id={item_id} payload={payload}")
                    processed += 1
                    phys_idx += 1
                    time.sleep(0.4)
                else:
                    log_writer.writerow([ts, item_id, payload, "ERROR", detail, phys_idx, "A"])
                    log_file.flush()
                    print(f"[HALTED] id={item_id} failed: {detail}")
                    break
    finally:
        if log_file:
            log_file.close()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="NIIMBOT D110 Micro QR Batch Printer")
    parser.add_argument("--input", type=Path, default=Path("data/batch_test_10.csv"))
    parser.add_argument("--log", type=Path, default=Path("data/print_audit_log.csv"))
    parser.add_argument("--out", type=Path, default=Path("output_preview"))
    parser.add_argument(
        "--paper",
        type=str,
        default=None,
        help=f"NIIMBOT D110 paper roll SKU (overrides config/active_paper.json; default: {DEFAULT_PAPER_SKU})",
    )
    parser.add_argument(
        "--paper-config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to JSON file containing ACTIVE_PAPER_SKU",
    )
    parser.add_argument(
        "--list-papers",
        action="store_true",
        help="List supported paper roll profiles and exit",
    )
    parser.add_argument(
        "--check-paper",
        action="store_true",
        help="Query D110 RFID tag via NiimPrintX get_rfid() to verify the loaded physical roll before printing",
    )
    parser.add_argument(
        "--two-up",
        action="store_true",
        help="2-in-1 flag mode: place two CSV rows per physical label (Block A + Fold + Block B)",
    )
    parser.add_argument(
        "--length-mm",
        type=int,
        default=None,
        help="Optional override for printable label length in mm",
    )
    parser.add_argument("--density", type=int, default=3, choices=[1, 2, 3, 4, 5])
    parser.add_argument("--dry-run", action="store_true", help="Render PNGs only without BLE print")
    parser.add_argument("--limit", type=int, default=None, help="Max physical labels to process in this run")
    args = parser.parse_args(argv)

    if args.list_papers:
        active_sku = load_active_paper_sku(args.paper_config)
        for profile in PAPER_PROFILES.values():
            marker = " [ACTIVE]" if profile.sku == active_sku else ""
            tail_info = f" + {profile.tail_length_mm}mm tail" if profile.tail_length_mm else ""
            print(
                f"{profile.sku}{marker}: {profile.printable_width_px}x{profile.printable_length_px}px "
                f"({profile.printable_length_mm}mm{tail_info}, layout={profile.layout}) - {profile.description}"
            )
        return

    selected_sku = args.paper if args.paper is not None else load_active_paper_sku(args.paper_config)
    profile = get_paper_profile(selected_sku)
    spec = LabelSpec(paper_sku=profile.sku, label_length_mm=args.length_mm)
    tail_note = f", tail={profile.tail_length_mm}mm ({profile.tail_length_px}px unprinted)" if profile.tail_length_mm else ""
    mode_note = ", mode=2-UP" if args.two_up else ""
    print(
        f"[PAPER] {profile.sku} -> {profile.printable_width_px}x{spec.label_length_px}px "
        f"(layout={spec.effective_layout}{tail_note}{mode_note})"
    )

    if args.check_paper:
        ok, message = check_loaded_paper(profile)
        print(f"[RFID {'OK' if ok else 'ERROR'}] {message}")
        if not ok:
            sys.exit(1)
        return

    run_batch(
        input_csv=args.input,
        audit_log=args.log,
        preview_dir=args.out,
        spec=spec,
        density=args.density,
        dry_run=args.dry_run,
        limit=args.limit,
        two_up=args.two_up,
    )


if __name__ == "__main__":
    main()
