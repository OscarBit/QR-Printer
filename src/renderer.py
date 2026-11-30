from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
import segno
from PIL import Image, ImageDraw, ImageFont

D110_DPI = 203
DOTS_PER_MM = 8
D110_HEAD_WIDTH_PX = 96  # 12 mm effective print head width
DEFAULT_CONFIG_PATH = Path("config/active_paper.json")


@dataclass(frozen=True)
class PaperProfile:
    """Physical die-cut roll specification for NIIMBOT D110 label media."""
    sku: str
    roll_width_mm: float
    printable_length_mm: int
    tail_length_mm: int = 0
    labels_per_roll: int = 0
    layout: str = "single"  # "single" (flat label) or "flag_dual" (foldable 2-sided cable flag)
    description: str = ""

    @property
    def printable_width_px(self) -> int:
        """Printable width in dots, strictly clamped to D110 96 px printhead width."""
        return min(int(round(self.roll_width_mm * DOTS_PER_MM)), D110_HEAD_WIDTH_PX)

    @property
    def printable_length_px(self) -> int:
        return self.printable_length_mm * DOTS_PER_MM

    @property
    def tail_length_px(self) -> int:
        return self.tail_length_mm * DOTS_PER_MM


DEFAULT_PAPER_SKU = "T12.5*74+35-60WHITE"

PAPER_PROFILES: dict[str, PaperProfile] = {
    "T12.5*74+35-60WHITE": PaperProfile(
        sku="T12.5*74+35-60WHITE",
        roll_width_mm=12.5,
        printable_length_mm=74,
        tail_length_mm=35,
        labels_per_roll=60,
        layout="flag_dual",
        description="Cable/flag die-cut roll (12.5x74 mm printable body + 35 mm unprinted tail, 60/roll)",
    ),
    "12x30-WHITE": PaperProfile(
        sku="12x30-WHITE",
        roll_width_mm=12.0,
        printable_length_mm=30,
        tail_length_mm=0,
        labels_per_roll=210,
        layout="single",
        description="Standard 12x30 mm flat die-cut roll",
    ),
    "12x40-WHITE": PaperProfile(
        sku="12x40-WHITE",
        roll_width_mm=12.0,
        printable_length_mm=40,
        tail_length_mm=0,
        labels_per_roll=160,
        layout="single",
        description="Standard 12x40 mm flat die-cut roll",
    ),
}


def get_paper_profile(sku: str) -> PaperProfile:
    """Resolve a paper profile by SKU (case-insensitive)."""
    if sku in PAPER_PROFILES:
        return PAPER_PROFILES[sku]
    normalized = sku.strip().upper()
    for key, profile in PAPER_PROFILES.items():
        if key.upper() == normalized:
            return profile
    available = ", ".join(PAPER_PROFILES.keys())
    raise ValueError(f"Unknown paper profile '{sku}'. Available profiles: {available}")


def load_active_paper_sku(config_path: Path = DEFAULT_CONFIG_PATH) -> str:
    """
    Load ACTIVE_PAPER_SKU from config/active_paper.json, defaulting to T12.5*74+35-60WHITE
    if the config file does not exist. Validates the resolved SKU against PAPER_PROFILES.
    """
    if not config_path.exists():
        return DEFAULT_PAPER_SKU
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {config_path}: {exc}") from exc

    sku = str(data.get("ACTIVE_PAPER_SKU", DEFAULT_PAPER_SKU)).strip()
    if not sku:
        return DEFAULT_PAPER_SKU
    return get_paper_profile(sku).sku


@dataclass(frozen=True)
class LabelSpec:
    """Physical and raster specification for NIIMBOT D110 labels."""
    paper_sku: str = DEFAULT_PAPER_SKU
    label_length_mm: int | None = None   # Optional override; defaults to paper profile printable length
    micro_version: str = "M4"            # "M4" (17x17) or "M3" (15x15)
    ecc_level: str = "Q"                 # ~25% ECC (M4-Q: max 13 alnum / 21 numeric; M4-M: ~15% ECC)
    module_scale: int = 4                # 4 px/module = 0.50 mm/module at 203 DPI
    quiet_zone_modules: int = 2          # ISO/IEC 18004 minimum for Micro QR
    rotate_deg: int = 90                 # Rotate landscape canvas to match 96px feed width
    text_font_size: int = 22             # Main human-readable ID font size (px at 203 DPI, auto-fits panel)
    subtext_font_size: int = 14          # Secondary symbology tag font size (px at 203 DPI)
    font_name: str = "arialbd.ttf"       # Bold TrueType font for crisp 1-bit thermal printing
    outer_margin_px: int = 16            # 2.0 mm safe margin from outer die-cut label edge
    fold_margin_px: int = 16             # 2.0 mm safe margin on each side of center fold crease

    @property
    def paper(self) -> PaperProfile:
        return get_paper_profile(self.paper_sku)

    @property
    def effective_length_mm(self) -> int:
        return self.label_length_mm if self.label_length_mm is not None else self.paper.printable_length_mm

    @property
    def label_length_px(self) -> int:
        return self.effective_length_mm * DOTS_PER_MM

    @property
    def effective_layout(self) -> str:
        # Avoid dual-flag layout if a short custom length override is provided
        if self.label_length_mm is not None and self.label_length_mm < 50:
            return "single"
        return self.paper.layout


def _load_font(font_name: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load requested TrueType font at exact pixel size, falling back to Pillow's built-in font."""
    try:
        return ImageFont.truetype(font_name, size=size)
    except OSError:
        return ImageFont.load_default(size=size)


def build_micro_qr_image(payload: str, spec: LabelSpec = LabelSpec()) -> Image.Image:
    """Generate a pure 1-bit Micro QR PIL Image with exact integer module scaling."""
    if not payload or not payload.strip():
        raise ValueError("QR payload cannot be empty.")

    qr = segno.make(
        payload.strip(),
        version=spec.micro_version,
        error=spec.ecc_level,
        micro=True,
        boost_error=False,
    )

    buf = BytesIO()
    qr.save(
        buf,
        kind="png",
        scale=spec.module_scale,
        border=spec.quiet_zone_modules,
        dark="#000000",
        light="#FFFFFF",
    )
    buf.seek(0)

    with Image.open(buf) as raw:
        return raw.convert("1")


def _draw_panel(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    qr_img: Image.Image,
    label_text: str,
    x_start: int,
    panel_width: int,
    spec: LabelSpec,
) -> None:
    """Render one Micro QR + bold human-readable text panel centered cleanly inside [x_start, x_start + panel_width)."""
    qr_w, qr_h = qr_img.size
    y_offset = (D110_HEAD_WIDTH_PX - qr_h) // 2
    gap_px = 6

    max_text_w = panel_width - qr_w - gap_px
    if max_text_w <= 16:
        qr_x = x_start + max((panel_width - qr_w) // 2, 0)
        canvas.paste(qr_img, (qr_x, y_offset))
        return

    main_size = spec.text_font_size
    main_font = _load_font(spec.font_name, main_size)
    while main_size > 12:
        bbox = draw.textbbox((0, 0), label_text, font=main_font)
        if (bbox[2] - bbox[0]) <= max_text_w:
            break
        main_size -= 1
        main_font = _load_font(spec.font_name, main_size)

    sub_text = f"{spec.micro_version}-{spec.ecc_level}"
    sub_font = _load_font(spec.font_name, spec.subtext_font_size)

    main_bbox = draw.textbbox((0, 0), label_text, font=main_font)
    sub_bbox = draw.textbbox((0, 0), sub_text, font=sub_font)
    main_w = main_bbox[2] - main_bbox[0]
    sub_w = sub_bbox[2] - sub_bbox[0]
    text_block_w = max(main_w, sub_w)

    # Horizontally center the combined [QR + gap + text] group inside the panel safe zone
    total_content_w = qr_w + gap_px + text_block_w
    content_x = x_start + max((panel_width - total_content_w) // 2, 0)
    canvas.paste(qr_img, (content_x, y_offset))

    text_x = content_x + qr_w + gap_px
    main_h = main_bbox[3] - main_bbox[1]
    sub_h = sub_bbox[3] - sub_bbox[1]
    line_gap = 8
    total_h = main_h + line_gap + sub_h
    start_y = (D110_HEAD_WIDTH_PX - total_h) // 2

    draw.text((text_x - main_bbox[0], start_y - main_bbox[1]), label_text, fill=0, font=main_font)
    draw.text((text_x - sub_bbox[0], start_y + main_h + line_gap - sub_bbox[1]), sub_text, fill=0, font=sub_font)


def _draw_fold_ticks(draw: ImageDraw.ImageDraw, fold_x: int, head_w: int, tick_len: int = 4) -> None:
    """Draw subtle edge-only fold registration ticks at x = fold_x (outside QR/text zone)."""
    draw.line([(fold_x, 0), (fold_x, tick_len - 1)], fill=0, width=1)
    draw.line([(fold_x, head_w - tick_len), (fold_x, head_w - 1)], fill=0, width=1)


def _finalize_canvas(canvas: Image.Image, output_path: Path, rotate_deg: int) -> Path:
    """Rotate landscape canvas to vertical 96 px D110 feed orientation and save 1-bit PNG."""
    final_img = canvas.rotate(rotate_deg, expand=True) if rotate_deg else canvas
    if final_img.mode != "1":
        raise RuntimeError(f"Invalid output mode {final_img.mode!r}; expected '1'.")
    if final_img.width != D110_HEAD_WIDTH_PX:
        raise RuntimeError(f"Invalid output width {final_img.width}px; expected {D110_HEAD_WIDTH_PX}px.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(output_path, format="PNG", optimize=True)
    return output_path


def render_label_png(
    payload: str,
    label_text: str,
    output_path: Path,
    spec: LabelSpec = LabelSpec(),
) -> Path:
    """
    Compose a 1-bit monochrome label ready for D110 printhead (width == 96 px).
    Supports both flat single-panel rolls and foldable dual-face cable flag rolls
    (e.g. T12.5*74+35-60WHITE: 592 px printable body, 35 mm tail unprinted).
    """
    qr_img = build_micro_qr_image(payload, spec)
    _, qr_h = qr_img.size
    head_w = spec.paper.printable_width_px

    if qr_h > head_w:
        raise ValueError(
            f"Micro QR height ({qr_h}px) exceeds D110 printhead width ({head_w}px)."
        )

    # Compose in landscape (printable_length_px x 96px), white background (1 in PIL mode '1')
    canvas = Image.new("1", (spec.label_length_px, head_w), 1)
    draw = ImageDraw.Draw(canvas)

    if spec.effective_layout == "flag_dual":
        # Two back-to-back 37 mm (296 px) flag faces with generous outer and fold margins
        half_w = spec.label_length_px // 2
        outer_pad = spec.outer_margin_px
        fold_pad = spec.fold_margin_px
        _draw_panel(
            canvas,
            draw,
            qr_img,
            label_text,
            x_start=outer_pad,
            panel_width=half_w - outer_pad - fold_pad,
            spec=spec,
        )
        _draw_panel(
            canvas,
            draw,
            qr_img,
            label_text,
            x_start=half_w + fold_pad,
            panel_width=half_w - fold_pad - outer_pad,
            spec=spec,
        )
        _draw_fold_ticks(draw, fold_x=half_w, head_w=head_w, tick_len=4)
    else:
        pad = min(spec.outer_margin_px, 8)
        _draw_panel(canvas, draw, qr_img, label_text, x_start=pad, panel_width=spec.label_length_px - 2 * pad, spec=spec)

    return _finalize_canvas(canvas, output_path, spec.rotate_deg)


def render_two_up_label_png(
    slot_a: tuple[str, str],
    slot_b: tuple[str, str] | None,
    output_path: Path,
    spec: LabelSpec = LabelSpec(),
) -> Path:
    """
    Compose a 2-in-1 ("Block A + Fold + Block B") 1-bit monochrome flag label
    for dual-block rolls such as T12.5*74+35-60WHITE (96 x 592 px).
    - Block A (x = 0..295 px): slot_a (payload_a, label_text_a)
    - Center fold (x = 296 px): subtle 4 px top/bottom edge registration ticks
    - Block B (x = 296..591 px): slot_b (payload_b, label_text_b), or blank if None
    """
    if spec.effective_layout != "flag_dual":
        raise ValueError(
            f"--two-up requires a dual-block paper profile (e.g. {DEFAULT_PAPER_SKU}); "
            f"got '{spec.paper.sku}' (layout={spec.effective_layout})."
        )

    head_w = spec.paper.printable_width_px
    payload_a, label_text_a = slot_a
    qr_a = build_micro_qr_image(payload_a, spec)
    if qr_a.height > head_w:
        raise ValueError(
            f"Micro QR height ({qr_a.height}px) exceeds D110 printhead width ({head_w}px)."
        )

    canvas = Image.new("1", (spec.label_length_px, head_w), 1)
    draw = ImageDraw.Draw(canvas)

    half_w = spec.label_length_px // 2  # 296 px for 74 mm body
    outer_pad = spec.outer_margin_px
    fold_pad = spec.fold_margin_px

    # Block A: x in [outer_pad, 296 - fold_pad)
    _draw_panel(
        canvas,
        draw,
        qr_a,
        label_text_a,
        x_start=outer_pad,
        panel_width=half_w - outer_pad - fold_pad,
        spec=spec,
    )

    # Center fold registration ticks at x = 296 (4 px top and bottom edges)
    _draw_fold_ticks(draw, fold_x=half_w, head_w=head_w, tick_len=4)

    # Block B: x in [296 + fold_pad, 592 - outer_pad) (left cleanly blank for odd trailing rows)
    if slot_b is not None:
        payload_b, label_text_b = slot_b
        qr_b = build_micro_qr_image(payload_b, spec)
        if qr_b.height > head_w:
            raise ValueError(
                f"Micro QR height ({qr_b.height}px) exceeds D110 printhead width ({head_w}px)."
            )
        _draw_panel(
            canvas,
            draw,
            qr_b,
            label_text_b,
            x_start=half_w + fold_pad,
            panel_width=half_w - fold_pad - outer_pad,
            spec=spec,
        )

    return _finalize_canvas(canvas, output_path, spec.rotate_deg)
