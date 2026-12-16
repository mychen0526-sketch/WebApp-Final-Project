"""Card layouts and color schemes for the 1080x1080 canvas (1080x1350 for BellD 編輯風).

Color schemes follow the frontend's STYLES (frontend/src/studio.js) so `style` 0–3 means the same
thing on both sides. Layout coordinates are canvas pixels; `empty_area` tells the image prompt (C)
which part of the picture to keep clean for text.
"""
from dataclasses import dataclass

CANVAS_SIZE = 1080
EDITORIAL_HEIGHT = 1350  # BellD 編輯風: 4:5 portrait


@dataclass(frozen=True)
class Layout:
    name: str
    alignment: str
    empty_area: str
    headline: tuple[int, int]
    highlight: tuple[int, int]
    desc: tuple[int, int]


@dataclass(frozen=True)
class ColorScheme:
    name: str
    primary: str
    accent: str
    mood: str
    headline: str
    highlight: str
    description: str


LAYOUTS: dict[str, Layout] = {
    "top": Layout("top", "center", "top third", (540, 120), (540, 230), (540, 310)),
    "bottom": Layout("bottom", "center", "bottom third", (540, 760), (540, 870), (540, 950)),
    "center": Layout("center", "center", "top and bottom bands", (540, 110), (540, 210), (540, 970)),
    "left": Layout("left", "left", "left half", (80, 380), (80, 500), (80, 580)),
}

COLOR_SCHEMES: list[ColorScheme] = [
    ColorScheme("科技深藍", "#31406a", "#8d84d6", "deep navy and soft violet, calm and trustworthy", "#FFFFFF", "#C9C3FF", "#E4E7F2"),
    ColorScheme("薄荷科技", "#35524f", "#7eb8b0", "dark teal with mint highlights, fresh and clean", "#FFFFFF", "#BFE6E0", "#E2F1EE"),
    ColorScheme("未來粉紫", "#7a4d6c", "#e3b7c6", "plum and blush pink, futuristic and warm", "#FFFFFF", "#F6D3DF", "#F3E6EC"),
    ColorScheme("精品暖金", "#4a4032", "#d4bc90", "dark bronze with warm gold, premium and refined", "#FFFFFF", "#EBD9B4", "#F1EADC"),
    # BellD 編輯風: the owner's Instagram look (@belld.ai) — a darkened, desaturated real photo, left-aligned
    # white headline, one vivid orange accent (kicker, underline, CTA). Drawn by the frontend's editorial
    # renderer at 1080×1350 (4:5); see frontend/src/lib/editorialCard.js.
    ColorScheme(
        "BellD 編輯風", "#141414", "#F26B21",
        "near-black charcoal and muted grey, desaturated, with a single vivid orange accent",
        "#FFFFFF", "#F26B21", "#D9D9D9",
    ),
]

# Index of the BellD 編輯風 scheme; keep in sync with STYLES in frontend/src/studio.js.
EDITORIAL_STYLE = 4

VISUAL_STYLES: dict[str, str] = {
    "abstract": "abstract technology visual, flowing light lines and data streams, depth of field",
    "isometric": "clean isometric 3D illustration of a concept, soft shadows, minimal objects",
    "geometric": "minimal geometric shapes and gradients, flat design, bold composition",
    "editorial": "editorial illustration style, conceptual metaphor, muted palette",
    # matches the stock photos (Pixabay) the BellD account uses behind its cards
    "photo": "moody low-key documentary photograph of real everyday objects, natural light, "
    "shallow depth of field, desaturated colors, shot on a 50mm lens, realistic texture",
}

DEFAULT_LAYOUT = "top"
DEFAULT_STYLE = 0
DEFAULT_VISUAL_STYLE = "abstract"


def resolve(
    layout: str | None,
    style: int | None,
    visual_style: str | None,
    image_mode: str | None = None,
    reference: dict | None = None,
) -> dict:
    """Return the design choice as a JSON-able dict (stored in canvas_json)."""
    style = DEFAULT_STYLE if style is None else style
    if not visual_style:
        # the editorial card sits on a real-looking photo, not an abstract render
        visual_style = "photo" if style == EDITORIAL_STYLE else DEFAULT_VISUAL_STYLE
    return {
        "layout": layout or DEFAULT_LAYOUT,
        "style": style,
        "visual_style": visual_style,
        # a real picture is only used when there is a reference to take it from
        "image_mode": (image_mode or "photo") if reference else "ai",
        "reference": reference,
    }


def layout_vars(layout: Layout) -> dict[str, str]:
    return {
        "layout.name": layout.name,
        "layout.alignment": layout.alignment,
        "layout.headline.x": str(layout.headline[0]),
        "layout.headline.y": str(layout.headline[1]),
        "layout.highlight.x": str(layout.highlight[0]),
        "layout.highlight.y": str(layout.highlight[1]),
        "layout.desc.x": str(layout.desc[0]),
        "layout.desc.y": str(layout.desc[1]),
        "empty_area": layout.empty_area,
    }


def scheme_vars(scheme: ColorScheme) -> dict[str, str]:
    return {
        "color_scheme.name": scheme.name,
        "color_scheme.mood": scheme.mood,
        "color_scheme.headline": scheme.headline,
        "color_scheme.highlight": scheme.highlight,
        "color_scheme.description": scheme.description,
    }


def is_editorial(scheme: ColorScheme) -> bool:
    return scheme is COLOR_SCHEMES[EDITORIAL_STYLE]
