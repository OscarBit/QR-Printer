import json
from pathlib import Path
import pytest
import zxingcpp
from PIL import Image
from src.renderer import (
    D110_HEAD_WIDTH_PX,
    DEFAULT_PAPER_SKU,
    LabelSpec,
    build_micro_qr_image,
    get_paper_profile,
    load_active_paper_sku,
    render_label_png,
    render_two_up_label_png,
)


def test_default_micro_qr_m4_q_dimensions_and_mode():
    spec = LabelSpec()  # Defaults to M4-Q
    assert spec.micro_version == "M4"
    assert spec.ecc_level == "Q"
    img = build_micro_qr_image("GEM-26-0001", spec)
    # M4 is 17x17 + 2px quiet zone per side = 21x21 modules; 21 * 4 = 84x84 px
    assert img.mode == "1"
    assert img.size == (84, 84)


def test_micro_qr_m3_m_dimensions_and_mode():
    spec = LabelSpec(micro_version="M3", ecc_level="M", module_scale=4, quiet_zone_modules=2)
    img = build_micro_qr_image("GEM-26-0001", spec)
    # M3 is 15x15 + 2px quiet zone per side = 19x19 modules; 19 * 4 = 76x76 px
    assert img.mode == "1"
    assert img.size == (76, 76)


def test_micro_qr_m4_m_dimensions_and_mode():
    spec = LabelSpec(micro_version="M4", ecc_level="M", module_scale=4, quiet_zone_modules=2)
    img = build_micro_qr_image("GEM-26-0001", spec)
    # M4 is 17x17 + 2px quiet zone per side = 21x21 modules; 21 * 4 = 84x84 px
    assert img.mode == "1"
    assert img.size == (84, 84)


def test_zxing_decodes_m4_q_from_rendered_two_up_png(tmp_path: Path):
    spec = LabelSpec()  # Defaults to T12.5*74+35-60WHITE + M4-Q
    out = tmp_path / "decode_two_up.png"
    render_two_up_label_png(
        slot_a=("GEM-26-0001", "GEM-26-0001"),
        slot_b=("GEM-26-0002", "GEM-26-0002"),
        output_path=out,
        spec=spec,
    )

    with Image.open(out) as rendered:
        # Decode directly from the saved 96x592 1-bit PNG (same bytes sent to D110)
        results = zxingcpp.read_barcodes(rendered.convert("L"))
        decoded = {r.text: r for r in results if r.format == zxingcpp.BarcodeFormat.MicroQRCode}
        assert set(decoded.keys()) == {"GEM-26-0001", "GEM-26-0002"}
        for text, res in decoded.items():
            assert res.ec_level == "Q"
            assert res.text == text


def test_zxing_decodes_m4_q_from_flat_12x30_png(tmp_path: Path):
    spec = LabelSpec(paper_sku="12x30-WHITE")
    out = tmp_path / "decode_flat.png"
    render_label_png("GEM-26-0001", "GEM-26-0001", out, spec)

    with Image.open(out) as rendered:
        results = zxingcpp.read_barcodes(rendered.convert("L"))
        micro_results = [r for r in results if r.format == zxingcpp.BarcodeFormat.MicroQRCode]
        assert len(micro_results) == 1
        assert micro_results[0].text == "GEM-26-0001"
        assert micro_results[0].ec_level == "Q"


def test_default_paper_profile_is_cable_flag_roll():
    profile = get_paper_profile(DEFAULT_PAPER_SKU)
    assert profile.sku == "T12.5*74+35-60WHITE"
    assert profile.printable_width_px == D110_HEAD_WIDTH_PX  # 12.5 mm clamped to 96 px
    assert profile.printable_length_px == 592                # 74 mm * 8 dots/mm
    assert profile.tail_length_px == 280                     # 35 mm * 8 dots/mm (unprinted)
    assert profile.labels_per_roll == 60
    assert profile.layout == "flag_dual"


def test_load_active_paper_sku_from_config_and_fallback(tmp_path: Path):
    missing_cfg = tmp_path / "missing.json"
    assert load_active_paper_sku(missing_cfg) == DEFAULT_PAPER_SKU

    valid_cfg = tmp_path / "active_paper.json"
    valid_cfg.write_text(json.dumps({"ACTIVE_PAPER_SKU": "12x40-WHITE"}), encoding="utf-8")
    assert load_active_paper_sku(valid_cfg) == "12x40-WHITE"

    invalid_cfg = tmp_path / "bad.json"
    invalid_cfg.write_text(json.dumps({"ACTIVE_PAPER_SKU": "INVALID-ROLL"}), encoding="utf-8")
    with pytest.raises(ValueError, match="Unknown paper profile"):
        load_active_paper_sku(invalid_cfg)


def test_render_default_flag_label_592px_dual_faces(tmp_path: Path):
    spec = LabelSpec()  # Defaults to T12.5*74+35-60WHITE
    out = tmp_path / "flag_1.png"
    render_label_png("GEM-26-0001", "GEM-26-0001", out, spec)

    with Image.open(out) as rendered:
        assert rendered.mode == "1"
        assert rendered.width == D110_HEAD_WIDTH_PX  # Must be 96 px
        assert rendered.height == 592                # 74 mm printable body (35 mm tail unprinted)

        # Verify both foldable 37 mm (296 px) flag halves contain QR + bold text ink
        upper_face = rendered.crop((0, 0, D110_HEAD_WIDTH_PX, 290))
        lower_face = rendered.crop((0, 302, D110_HEAD_WIDTH_PX, 592))
        assert upper_face.histogram()[0] >= 2500
        assert lower_face.histogram()[0] >= 2500

        # Center fold crease (interior away from 4 px edge registration ticks) remains clear white
        crease_interior = rendered.crop((6, 292, D110_HEAD_WIDTH_PX - 6, 300))
        assert crease_interior.histogram()[0] == 0


def test_render_two_up_distinct_blocks_and_4px_fold_ticks(tmp_path: Path):
    spec = LabelSpec()  # T12.5*74+35-60WHITE
    out = tmp_path / "two_up_1_2.png"
    render_two_up_label_png(
        slot_a=("GEM-26-0001", "GEM-26-0001"),
        slot_b=("GEM-26-0002", "GEM-26-0002"),
        output_path=out,
        spec=spec,
    )

    with Image.open(out) as rendered:
        assert rendered.mode == "1"
        assert rendered.size == (D110_HEAD_WIDTH_PX, 592)

        # After 90 deg CCW rotation: landscape x=0..295 (Block A) -> portrait y=296..591,
        # landscape x=296..591 (Block B) -> portrait y=0..295, fold x=296 -> portrait y=295.
        block_b = rendered.crop((0, 0, D110_HEAD_WIDTH_PX, 290))
        block_a = rendered.crop((0, 302, D110_HEAD_WIDTH_PX, 592))
        assert block_a.histogram()[0] >= 2500
        assert block_b.histogram()[0] >= 2500
        # Two distinct rows must produce distinct rasters in Block A vs Block B
        assert block_a.tobytes() != block_b.tobytes()

        # Exact 4 px edge fold ticks at y = 295 (x=0..3 and x=92..95 black; interior white)
        fold_y = 591 - 296
        for x in range(4):
            assert rendered.getpixel((x, fold_y)) == 0
            assert rendered.getpixel((D110_HEAD_WIDTH_PX - 1 - x, fold_y)) == 0
        for x in range(4, D110_HEAD_WIDTH_PX - 4):
            assert rendered.getpixel((x, fold_y)) != 0

        # Outer die-cut margins (top 16 px and bottom 16 px) stay completely blank white
        assert rendered.crop((0, 0, D110_HEAD_WIDTH_PX, 16)).histogram()[0] == 0
        assert rendered.crop((0, 592 - 16, D110_HEAD_WIDTH_PX, 592)).histogram()[0] == 0


def test_render_two_up_odd_trailing_row_leaves_block_b_blank(tmp_path: Path):
    spec = LabelSpec()  # T12.5*74+35-60WHITE
    out = tmp_path / "two_up_odd.png"
    render_two_up_label_png(
        slot_a=("GEM-26-0009", "GEM-26-0009"),
        slot_b=None,
        output_path=out,
        spec=spec,
    )

    with Image.open(out) as rendered:
        assert rendered.mode == "1"
        assert rendered.size == (D110_HEAD_WIDTH_PX, 592)

        # Block B (upper half y=0..290) must be completely unprinted white
        block_b = rendered.crop((0, 0, D110_HEAD_WIDTH_PX, 290))
        assert block_b.histogram()[0] == 0

        # Block A (lower half y=302..592) must contain full QR + bold text ink
        block_a = rendered.crop((0, 302, D110_HEAD_WIDTH_PX, 592))
        assert block_a.histogram()[0] >= 2500


def test_render_two_up_rejects_flat_single_paper(tmp_path: Path):
    spec = LabelSpec(paper_sku="12x30-WHITE")
    with pytest.raises(ValueError, match="dual-block"):
        render_two_up_label_png(("GEM-26-0001", "GEM-26-0001"), None, tmp_path / "bad.png", spec)


def test_render_flat_12x30_label_matches_d110_head_width(tmp_path: Path):
    spec = LabelSpec(paper_sku="12x30-WHITE", rotate_deg=90)
    out = tmp_path / "label_12x30.png"
    render_label_png("GEM-26-0001", "GEM-26-0001", out, spec)

    with Image.open(out) as rendered:
        assert rendered.mode == "1"
        assert rendered.width == D110_HEAD_WIDTH_PX  # Must be 96 px
        assert rendered.height == 240                # 30 mm * 8 dots/mm
        # Confirm readable bold text renders substantial black ink in the upper text zone
        text_zone = rendered.crop((0, 0, D110_HEAD_WIDTH_PX, 150))
        assert text_zone.histogram()[0] >= 800


def test_render_flat_12x40_label_dimensions(tmp_path: Path):
    spec = LabelSpec(paper_sku="12x40-WHITE")
    out = tmp_path / "label_12x40.png"
    render_label_png("GEM-26-0001", "GEM-26-0001", out, spec)

    with Image.open(out) as rendered:
        assert rendered.mode == "1"
        assert rendered.width == D110_HEAD_WIDTH_PX
        assert rendered.height == 320  # 40 mm * 8 dots/mm


def test_unknown_paper_sku_raises_value_error():
    with pytest.raises(ValueError, match="Unknown paper profile"):
        get_paper_profile("NON-EXISTENT-SKU")


def test_payload_overflow_raises_error():
    spec = LabelSpec(micro_version="M3", ecc_level="M")
    with pytest.raises(ValueError):
        # M3-M max alphanumeric capacity is 11 chars
        build_micro_qr_image("THIS-PAYLOAD-IS-TOO-LONG", spec)
