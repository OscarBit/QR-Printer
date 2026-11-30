---
description: Run TDD verification, dry-run render check, and execute a controlled print test on NIIMBOT D110
---

# Workflow: XP Verification & Test Print

1. Run unit tests to verify Micro QR M3-Q geometry and 1-bit raster compliance:
   `pytest -v`
2. Perform a dry-run render of `data/batch_test_10.csv` into `output_preview/` without touching Bluetooth:
   `python -m src.printer_cli --input data/batch_test_10.csv --dry-run`
3. Inspect the generated PNG dimensions (`96 x <length_px>`) and confirm `data/print_audit_log.csv` is clean.
4. If the user confirms the D110 is powered on and paired in Windows Bluetooth settings (with mobile app closed), print **1 single calibration label** first (`--limit 1`), verify scan readability with a Micro QR scanner app, and then run the remaining 9 labels.