# XP Execution Plan: NIIMBOT D110 Micro QR Pipeline

## Iteration 0 — Environment & Spike (15 min)
- [ ] Create virtual environment in Windows PowerShell (`python -m venv .venv && .\.venv\Scripts\Activate.ps1`).
- [ ] Install stack: `pip install segno pillow pytest NiimPrintX`.
- [ ] Pair `D110` in Windows Bluetooth settings and verify BLE discovery via `python -m NiimPrintX.cli info -m d110` (or verify `NiimPrintX` CLI flags with `--help`).

## Iteration 1 — TDD Raster Engine (`src/renderer.py` + `tests/test_renderer.py`)
- [ ] Run `pytest -v` to confirm `76x76 px` Micro QR M3-Q generation (`scale=4, border=2`) and `96 x 240 px` (12×30 mm) 1-bit label canvas output.
- [ ] Run `--dry-run` on `data/batch_test_10.csv` and visually inspect `output_preview/1.png`.

## Iteration 2 — Single-Label Hardware Calibration (`--limit 1`)
- [ ] Print row 1 (`GEM-26-0001`) at thermal density `-d 3`.
- [ ] Validate scan speed using a Micro QR-capable scanner (ZXing / Cognex).
- [ ] Tune `--density` (`2` to `4`) or `label_length_mm` (`30` vs `40` mm) to match your physical roll.

## Iteration 3 — 10-Label Batch & Resume Verification
- [ ] Run full 10-row test batch (`data/batch_test_10.csv`).
- [ ] Re-run the exact same command to verify idempotency (0 duplicate prints; all 10 skipped via `data/print_audit_log.csv`).

## Iteration 4 — Scale to 1,000+ Production Dataset
- [ ] Swap `--input` to your production CSV (`id,qr_payload,label_text`).
- [ ] Print in ~200-label roll segments; swap roll on paper-out and re-run command to resume seamlessly.