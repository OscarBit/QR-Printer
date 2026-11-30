# NIIMBOT D110 Micro QR Batch Pipeline

A test-driven Windows batch printing pipeline for **NIIMBOT D110** thermal label printers (203 DPI / 8 dots/mm, 96 px effective printhead width) using ISO/IEC 18004 **Micro QR** codes, multi-paper roll profiles, **2-in-1 (`--two-up`) cable/flag layouts**, RFID pre-flight roll verification, and idempotent CSV audit logging.

---

## Key Features

- **Strict 1-Bit Thermal Rasterization:** Renders pure 1-bit monochrome (`PIL` mode `"1"`) PNGs at `96 px` printhead width with zero anti-aliasing and exact integer module scaling (`scale=4`, `border=2`).
- **ISO/IEC 18004 Micro QR Symbology:** Defaults to **`M4-Q`** (17×17 modules + 2-module quiet zone = `84×84 px`, ~25% ECC, max 13 alnum / 21 numeric) and also supports **`M4-M`** (`84×84 px`, ~15% ECC) and **`M3-M`** (`76×76 px`, ~15% ECC). Verified programmatically by `zxing-cpp` decode tests in `pytest`.
  - *Scanner note:* Apple's built-in iOS Camera app only decodes standard Model 2 QR codes, **not** ISO Micro QR codes (`M1`–`M4`). Use a Micro QR-capable scanner app (e.g., Cognex Barcode Scanner, Scandit, QRbot, or ZXing-based scanner) to scan Micro QR labels on iPhone.
- **Readable Bold Thermal Typography:** Uses **Arial Bold (`arialbd.ttf`)** rendered directly in 1-bit monochrome with automatic width fit and fallback to Pillow's built-in font.
- **Multi-Paper Roll Support:** Switch rolls via `--paper <SKU>` or `config/active_paper.json` without touching code. Defaults to **`T12.5*74+35-60WHITE`** cable/flag labels.
- **2-in-1 Cable/Flag Mode (`--two-up`):** Prints two distinct CSV rows per physical `T12.5*74+35-60WHITE` label (`Block A + 4 px Fold Ticks + Block B`), leaving Block B cleanly blank for an odd trailing row.
- **Pre-Flight RFID Check (`--check-paper`):** Queries `NiimPrintX`'s `PrinterClient.get_rfid()` to verify the physical roll loaded in the D110 (capacity — allowing NIIMBOT's standard up to +25% RFID overage buffer, e.g., `72` on a 60-label `T12.5*74+35-60WHITE` roll — and remaining labels) before printing.
- **Idempotent Audit Log & Safe Resume:** Logs every printed QR ID individually to `data/print_audit_log.csv` with `physical_label_index` and `slot` (`A`/`B`) so interrupted batches resume cleanly after roll swaps with zero duplicate prints.
- **Resilient Persistent BLE Session & Auto-Reconnect:** `D110Session` reuses a single BLE connection across the batch, handles short `< 4`-byte `GET_PRINT_STATUS` packets without crashing, automatically reconnects with exponential backoff (`--max-retries`, `--retry-delay`) on transient BLE errors, and checks `heartbeat()` / `get_rfid()` to halt immediately with `[REFILL NEEDED]` when paper runs out or the cover is open.
- **Hardened CLI Fallback (`send_to_d110`):** Wraps `NiimPrintX.cli` with `-vv`, `NO_COLOR=1`, and `PYTHONWARNINGS=ignore::FutureWarning`, combines `stdout` + `stderr` on error, and requires `"Print job completed"` alongside exit code `0`.

---

## Project Structure

```text
QR_HACK/
├── .gitignore                  # Excludes .venv/, data/, output_preview/, and *.log
├── pyproject.toml              # Project metadata, runtime/dev dependencies, pytest config
├── config/
│   └── active_paper.json       # Persistent ACTIVE_PAPER_SKU default ("T12.5*74+35-60WHITE")
├── data/                       # (git-ignored) Local batch CSVs & print_audit_log.csv
│   ├── batch_test_10.csv       # Example 10-row dataset (id,qr_payload,label_text)
│   └── print_audit_log.csv     # Created on live prints; tracks id, status, physical_label_index, slot
├── output_preview/             # (git-ignored) Rendered 1-bit PNGs (dry-run & live print cache)
├── src/
│   ├── renderer.py             # Pure Micro QR & 1-bit canvas composition + PaperProfile registry
│   └── printer_cli.py          # Batch runner, --two-up pairing, --check-paper RFID, BLE dispatch
├── tests/
│   ├── test_renderer.py        # Unit tests for pixel geometry, 1-bit mode, paper profiles, 2-up layout
│   └── test_printer_cli.py     # Unit tests for CLI flags, active_paper.json, audit resume, RFID checks
├── .agent/
│   ├── rules/xp-engineering.md # XP & thermal rasterization engineering rules
│   └── workflows/test-batch.md # TDD + dry-run + calibration print workflow
├── GEMINI.md                   # Project context & strict hardware constraints
├── PLAN.md                     # XP iteration plan
└── README.md                   # This documentation
```

---

## Windows Environment Setup

This project uses **Python 3.13** in `.venv` managed via `uv`.

```powershell
# 1. Create virtual environment (Python 3.13)
uv venv --python 3.13 --seed

# 2. Install project & dev/test dependencies from pyproject.toml
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"

# 3. Install NiimPrintX CLI/BLE stack (not published on PyPI)
#    Note: bleak==0.22.3 is pinned because NiimPrintX's bluetooth.py accesses BLEDevice.metadata,
#    which was removed in bleak >= 1.0. ImageMagick/pycairo are NOT required for CLI printing.
git clone --depth 1 https://github.com/labbots/NiimPrintX.git .venv\src\NiimPrintX
Set-Content -Path .venv\Lib\site-packages\niimprintx.pth -Value (Resolve-Path .venv\src\NiimPrintX).Path -Encoding utf8

# 4. (Optional) Activate the virtual environment in your PowerShell session
.\.venv\Scripts\Activate.ps1
```

---

## Supported Paper Roll Profiles

Configured in `src/renderer.py` (`PAPER_PROFILES`):

| SKU | Physical Roll | Printable Canvas (203 DPI) | Unprinted Tail | Roll Capacity | Layout |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`T12.5*74+35-60WHITE`** *(default)* | 12.5 × 74 + 35 mm cable/flag | **`96 × 592 px`** (12.5 mm clamped to 96 px head) | 35 mm (`280 px`) | 60 labels | `flag_dual` (1-up mirrored or `--two-up` 2-in-1) |
| **`12x30-WHITE`** | 12 × 30 mm flat label | **`96 × 240 px`** | — | 210 labels | `single` |
| **`12x40-WHITE`** | 12 × 40 mm flat label | **`96 × 320 px`** | — | 160 labels | `single` |

### Active Paper Precedence
1. `--paper <SKU>` CLI flag (highest priority)
2. `ACTIVE_PAPER_SKU` in `config/active_paper.json`
3. Built-in default: `T12.5*74+35-60WHITE`

To change the default roll permanently without editing code, edit `config/active_paper.json`:

```json
{
  "ACTIVE_PAPER_SKU": "T12.5*74+35-60WHITE"
}
```

---

## `T12.5*74+35-60WHITE` Flag Layout (1-Up vs `--two-up`)

Before rotating 90° for the vertical 96 px D110 thermal feed, the 74 mm (`592 px`) printable body is structured as two 37 mm (`296 px`) blocks separated by subtle **4 px** edge-only fold registration ticks at `x = 296`:

```text
|<---------- 296 px (37 mm) ---------->|<---------- 296 px (37 mm) ---------->|  (35 mm / 280 px tail)
+--------------------------------------+--------------------------------------+
|                Block A               |               Block B                |   [unprinted wrap tail]
|   [76x76 Micro QR]  GEM-26-0001      |   [76x76 Micro QR]  GEM-26-0002      |
|                     M3-M             |                     M3-M             |
+--------------------------------------+--------------------------------------+
x=0                                  x=296 (4 px edge ticks)                x=591
```

- **1-Up Mode (default):** Mirrors the same CSV row on both Block A and Block B so a folded cable flag is readable and scannable from both sides.
- **2-in-1 Mode (`--two-up`):** Consumes two pending CSV rows per physical label — Row 1 in Block A, Row 2 in Block B. If the batch has an odd number of pending rows, Block B on the final label is left cleanly blank.

---

## Micro QR Capacity Reference (ISO/IEC 18004)

> **Note:** ISO/IEC 18004 Micro QR Version **M3** supports ECC levels `L` and `M` only (ECC `Q` is only defined on **M4**).

| Spec | Modules (+ Border 2) | Size at `scale=4` | ECC Level | Max Alphanumeric | Max Numeric | Max Bytes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`M4-Q`** *(default)* | 17×17 (`21×21`) | **`84×84 px`** (10.5 mm) | ~25% (`Q`) | **13** chars | **21** digits | 9 bytes |
| **`M4-M`** | 17×17 (`21×21`) | **`84×84 px`** (10.5 mm) | ~15% (`M`) | **18** chars | **30** digits | 13 bytes |
| **`M3-M`** | 15×15 (`19×19`) | **`76×76 px`** (9.5 mm) | ~15% (`M`) | **11** chars | **18** digits | 7 bytes |

Payloads exceeding capacity raise a `ValueError` immediately before rendering or sending bytes to the printer.

---

## CSV Input & Audit Log Format

### Input CSV (`--input`)
```csv
id,qr_payload,label_text
1,GEM-26-0001,GEM-26-0001
2,GEM-26-0002,GEM-26-0002
```

### Audit Log (`data/print_audit_log.csv`)
Created automatically during live prints (untouched during `--dry-run`):

```csv
timestamp,id,qr_payload,status,detail,physical_label_index,slot
2026-11-25 18:40:01,1,GEM-26-0001,OK,,1,A
2026-11-25 18:40:01,2,GEM-26-0002,OK,,1,B
```

- Any `id` with `status == "OK"` is automatically skipped on subsequent runs.
- If a roll runs out mid-batch, swap the roll and re-run the exact same command to resume from the next pending ID.

---

## Common Commands (Windows PowerShell)

```powershell
# Run full unit test suite (26 tests, no Bluetooth hardware required)
.\.venv\Scripts\python.exe -m pytest -v

# List configured paper profiles (marks active config)
.\.venv\Scripts\python.exe -m src.printer_cli --list-papers

# Pre-flight BLE check: verify physical roll loaded in D110 via RFID
.\.venv\Scripts\python.exe -m src.printer_cli --check-paper

# Verify NiimPrintX BLE connectivity & printer firmware/serial info
.\.venv\Scripts\python.exe -m NiimPrintX.cli info -m d110

# Dry-run 2-in-1 flag render (10 CSV rows -> 5 PNGs of 96x592 px in output_preview/)
.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --two-up --dry-run

# Dry-run 1-up flag render (10 CSV rows -> 10 mirrored PNGs of 96x592 px)
.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --dry-run

# Switch paper roll on the fly without editing code
.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --paper 12x30-WHITE --dry-run

# Print 1 calibration 2-in-1 label (IDs 1 & 2) on NIIMBOT D110
.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --two-up --density 3 --limit 1

# Execute full 10-row batch in 2-in-1 mode (resumes cleanly after calibration label)
.\.venv\Scripts\python.exe -m src.printer_cli --input data/batch_test_10.csv --two-up --density 3
```

---

## Hardware & BLE Checklist Before Printing

1. Power on the **NIIMBOT D110** and pair it in Windows Bluetooth settings.
2. **Close the NIIMBOT mobile app** on nearby phones to prevent BLE GATT lock contention.
3. Run `--check-paper` to confirm the loaded RFID roll matches your active paper profile (`T12.5*74+35-60WHITE`).
4. Print **1 calibration label** (`--limit 1`) at `--density 3` (note: `NiimPrintX` clamps D110 density values `> 3` down to `3`), scan the Micro QR to confirm readability, then run the remaining batch.
