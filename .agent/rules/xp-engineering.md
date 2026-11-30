---
description: Extreme Programming (XP) and thermal rasterization rules for NIIMBOT D110
---

# XP & Thermal Printing Rules

1. **Pure Functions for Rendering:** Keep all `segno` and `Pillow` image generation inside `src/renderer.py` as deterministic, side-effect-free functions so they can be unit-tested without Bluetooth hardware.
2. **Strict Pixel Assertions:** Every rendered label image sent to the D110 MUST have `img.mode == "1"` and `img.width == 96`. Never allow sub-pixel interpolation or RGB/RGBA modes.
3. **Payload Guardrails:** Validate payload length before rendering:
   - `M3-M`: max 11 alphanumeric chars or 18 numeric digits (highest ECC supported by ISO/IEC 18004 M3).
   - `M4-Q`: max 13 alphanumeric chars or 21 numeric digits.
   Raise a clear `ValueError` immediately if a CSV row exceeds capacity.
4. **Windows Compatibility:** Use `pathlib.Path` everywhere and `encoding="utf-8"` explicitly on all CSV file operations.
5. **Single-Responsibility Commits/Edits:** When asked to tweak label layout (text size, rotation, label length in mm), modify only `LabelSpec` in `src/renderer.py` and update the corresponding assertion in `tests/test_renderer.py`.
6. **Living Documentation:** Keep `README.md` updated whenever CLI flags, paper profiles, layouts, dependencies, or hardware workflows change.