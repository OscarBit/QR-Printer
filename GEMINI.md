# Project Context: NIIMBOT D110 Micro QR Batch Pipeline

## Role & Engineering Mindset
You are acting as a **Senior Software Engineer** pair-programming on Windows using **Extreme Programming (XP)** principles:
- **Simplicity (YAGNI):** Solve only today's validated requirement. No over-engineered abstractions.
- **Test-First (TDD):** Verify pixel geometry, 1-bit color mode, and Micro QR payload constraints via `pytest` before sending any bytes over Bluetooth.
- **Small Releases & Fast Feedback:** Validate with 1 physical label first, then a 10-label dry-run/print batch, before scaling to 1,000+ labels.
- **Idempotency & Auditability:** Every print attempt must be logged to `data/print_audit_log.csv` so interrupted batches resume cleanly after roll changes.

## Hardware & Protocol Constraints (Strict)
- **Target Device:** NIIMBOT D110 (203 DPI = 8 dots/mm).
- **Effective Print Head Width:** **96 px** (12 mm max printable width on 12–15 mm label rolls).
- **Supported Paper Roll Profiles (`--paper`, configured in `src/renderer.py`, default persisted in `config/active_paper.json`):**
  - **`T12.5*74+35-60WHITE` (Default):** Cable/flag die-cut roll — 12.5 mm width clamped to **96 px**, **74 mm (592 px)** printable body split into two 37 mm (296 px) blocks (`Block A: x=0..295`, 4 px edge fold ticks at `x=296`, `Block B: x=296..591`) + **35 mm (280 px)** unprinted wrap-around tail (60 labels/roll).
    - Supports **1-up** (same QR mirrored on both foldable faces) and **`--two-up` 2-in-1 mode** (two distinct CSV rows per physical label — Block A + Fold + Block B, leaving Block B blank on odd trailing rows; `data/print_audit_log.csv` logs per-ID `physical_label_index` and `slot` `A`/`B`).
  - **`12x30-WHITE`:** Standard flat roll — **96×240 px** (12×30 mm).
  - **`12x40-WHITE`:** Standard flat roll — **96×320 px** (12×40 mm).
- **Active Paper Precedence:** `--paper <SKU>` CLI flag > `ACTIVE_PAPER_SKU` in `config/active_paper.json` > `T12.5*74+35-60WHITE`.
- **Pre-Flight RFID Verification:** `--check-paper` queries `NiimPrintX` `PrinterClient.get_rfid()` to verify the loaded physical roll capacity/remaining labels before printing.
- **Symbology:** ISO/IEC 18004 **Micro QR** (`micro=True`), default **Version M4** (17×17 modules, **ECC Level Q ~25%**, max 13 alphanumeric / 21 numeric); also supports **M4-M** (~15% ECC) and **M3-M** (15×15 modules).
- **Raster Rules:**
  - Pure **1-bit monochrome** (`PIL.Image` mode `"1"`), zero alpha channel, zero anti-aliasing.
  - Integer module scaling (`scale=4` -> 0.50 mm/module; minimum `scale=3` -> 0.375 mm/module).
  - Minimum quiet zone: `border=2` modules on all sides.
  - M4-Q / M4-M (`17x17` + `border=2` = `21x21` modules) at `scale=4` produces an **84×84 px** (`10.5×10.5 mm`) code; M3-M produces a **76×76 px** (`9.5×9.5 mm`) code. Both fit cleanly inside the 96 px print head width and are verified via `zxing-cpp` decode tests in `pytest`.
- **Transport Stack (Windows):** `NiimPrintX` (BLE via `bleak==0.22.3`) or `niimprint`. Close mobile NIIMBOT apps before running Windows BLE jobs to prevent GATT lock contention.

## Environment & Commands (Windows PowerShell)
- **Run unit tests:** `.\.venv\Scripts\python.exe -m pytest -v`
- **List paper profiles (marks active config):** `.\.venv\Scripts\python.exe -m src.printer_cli --list-papers`
- **Verify loaded D110 RFID roll before printing:** `.\.venv\Scripts\python.exe -m src.printer_cli --check-paper`
- **Dry-run 2-in-1 flag render (10 rows -> 5 PNGs of 96×592 px):** `.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --two-up --dry-run`
- **Switch paper roll without editing code:** `.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --paper 12x30-WHITE --dry-run`
- **Execute 2-in-1 batch print (1 calibration label = 2 IDs):** `.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --two-up --density 3 --limit 1`