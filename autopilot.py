import os
import re
import sys
import json
import time
import glob
import textwrap
import subprocess
from io import StringIO
from urllib.parse import quote
from datetime import datetime, timezone, timedelta

import numpy as np
import pandas as pd
import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

IST = timezone(timedelta(hours=5, minutes=30))
SHEET_URL = os.environ.get("SHEET_URL", "").strip()
REPO_RAW_BASE = os.environ.get("REPO_RAW_BASE", "").strip()
if REPO_RAW_BASE and not REPO_RAW_BASE.endswith("/"):
    REPO_RAW_BASE += "/"

MAKE_WEBHOOK_URL = os.environ.get("MAKE_WEBHOOK_URL", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

# 1 fresh high-CTR image pin per run + 1 daily video to Telegram
PINS_PER_RUN = 1
ENABLE_AUTO_VIDEO = True
DUPLICATE_COOLDOWN_DAYS = 14
MUSIC_FILE = "assets/music/bg.mp3"
CUSTOM_VIDEO_DIR = "assets/videos"
FONTS_DIR = "assets/fonts"
HISTORY_FILE = "posted_history.json"
SITE_BASE_URL = "https://sahilansari-ui.github.io/studioaura/"

HOLIDAY_PRIORITY_IDS = {"P06", "P07", "P08", "P15", "P18", "P20", "P24"}
CATEGORY_ORDER = ["office", "evening", "athleisure", "luxury", "minimal"]

PREFIX_TO_CATEGORY = {
    "office": ("Quiet Luxury Office", "Quiet Luxury Office Outfits"),
    "evening": ("Evening & Date Chic", "Modest Evening & Date Looks"),
    "athleisure": ("Clean Athleisure", "Elevated Athleisure & Gym Chic"),
    "luxury": ("Luxury Bags & Accessories", "Luxury Handbags & Fine Jewelry"),
    "minimal": ("Minimal Everyday", "Minimal Capsule Wardrobe"),
}

CATEGORY_DEFAULT_IMAGE = {
    "Quiet Luxury Office": "assets/arena/office_01_full.jpg",
    "Evening & Date Chic": "assets/arena/evening_01_full.jpg",
    "Clean Athleisure": "assets/arena/athleisure_01_full.jpg",
    "Luxury Bags & Accessories": "assets/arena/luxury_01_full.jpg",
    "Minimal Everyday": "assets/arena/minimal_01_full.jpg",
}

# High-search US Pinterest SEO keywords & magazine headlines per category
CATEGORY_SEO = {
    "Quiet Luxury Office": {
        "kicker": "QUIET LUXURY OFFICE EDIT",
        "collage_title": "4 Old Money Work Outfits",
        "collage_sub": "Modest Winter Office Capsule • Shop All 4 Looks",
        "seo_suffix": "Quiet Luxury Work Outfit Ideas 2026",
        "keywords": "quiet luxury workwear, old money office outfit, modest business casual women, winter capsule wardrobe, amazon fashion finds",
        "hashtags": "#QuietLuxury #OldMoneyStyle #WorkwearStyle #ModestOfficeWear #CapsuleWardrobe",
    },
    "Evening & Date Chic": {
        "kicker": "HOLIDAY EVENING EDIT",
        "collage_title": "4 Classy Holiday Party Looks",
        "collage_sub": "Elegant Dinner & NYE Dresses • Verified Finds",
        "seo_suffix": "Classy Holiday Dinner & Party Dress Ideas",
        "keywords": "modest holiday party dress, classy dinner date outfit, satin midi dress amazon finds, winter evening elegance, quiet luxury dress",
        "hashtags": "#HolidayOutfits #EveningElegance #ModestFashion #QuietLuxury #DinnerDateLook",
    },
    "Clean Athleisure": {
        "kicker": "CLEAN GIRL ATHLEISURE",
        "collage_title": "4 Clean Girl Off-Duty Looks",
        "collage_sub": "Pilates to Coffee Neutral Capsule • Shop The Edit",
        "seo_suffix": "Clean Girl Aesthetic & Neutral Athleisure Finds",
        "keywords": "clean girl athleisure outfit, pilates princess aesthetic, neutral gym essentials, cozy winter errands outfit, amazon athleisure finds",
        "hashtags": "#CleanGirlAesthetic #AthleisureStyle #NeutralOutfits #PilatesStyle #AmazonFinds",
    },
    "Luxury Bags & Accessories": {
        "kicker": "OLD MONEY ACCESSORIES",
        "collage_title": "4 Timeless Luxury Gift Finds",
        "collage_sub": "Everyday Gold Jewelry & Watches • Under $50 Picks",
        "seo_suffix": "Old Money Jewelry, Watch & Bag Gift Ideas",
        "keywords": "old money jewelry aesthetic, dainty gold layering necklace, vintage tank watch women, quiet luxury gift guide, amazon luxury finds",
        "hashtags": "#OldMoneyAesthetic #GoldJewelry #LuxuryGiftGuide #QuietLuxury #AmazonJewelry",
    },
    "Minimal Everyday": {
        "kicker": "MINIMAL WINTER CAPSULE",
        "collage_title": "4 Effortless Everyday Looks",
        "collage_sub": "Neutral Minimalist Wardrobe Formula • Shop Now",
        "seo_suffix": "Minimalist Winter Outfit Ideas & Capsule Basics",
        "keywords": "minimalist capsule wardrobe, neutral winter outfit ideas, timeless everyday style, chic modest outfits, amazon wardrobe staples",
        "hashtags": "#MinimalistStyle #CapsuleWardrobe #NeutralAesthetic #QuietLuxury #WinterOutfits",
    },
}

FB_HOOKS = [
    "Which detail makes this look feel effortlessly expensive? Rate it 1–10 ✨",
    "Would you wear this for a winter dinner or weekday meeting? Drop your score (1–10) 👇",
    "Proof that quiet luxury needs zero loud logos. Saving this capsule look? ✨",
    "3-second outfit check: timeless neutral tailoring or bold holiday tones? Tell us below 👇",
    "Old money elegance made wearable every day. Rate this look from 1 to 10 ✨",
]

LUXURY_VIDEO_QUOTES = {
    "Quiet Luxury Office": (
        "Old Money Rule",
        "Structured tailoring, neutral tones, zero logos.",
    ),
    "Evening & Date Chic": (
        "Evening Grace",
        "Fluid silhouettes that quietly command the room.",
    ),
    "Clean Athleisure": (
        "Off-Duty Uniform",
        "Sculpted neutrals from pilates to coffee runs.",
    ),
    "Luxury Bags & Accessories": (
        "Finishing Touch",
        "One timeless piece elevates the whole look.",
    ),
    "Minimal Everyday": (
        "Less, But Better",
        "Crisp essentials made to wear on repeat.",
    ),
}

# High-readability magazine serif + bold sans + video script fonts
FONT_SPECS = {
    "serif_bold": {
        "filename": "PlayfairDisplay-Bold.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Playfair+Display:700",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/playfairdisplay/static/PlayfairDisplay-Bold.ttf",
            "https://github.com/google/fonts/raw/main/ofl/cormorantgaramond/CormorantGaramond-Bold.ttf",
        ],
    },
    "serif_italic": {
        "filename": "CormorantGaramond-Italic.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Cormorant+Garamond:600italic",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/cormorantgaramond/CormorantGaramond-SemiBoldItalic.ttf",
        ],
    },
    "sans_bold": {
        "filename": "Montserrat-SemiBold.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Montserrat:600",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/montserrat/static/Montserrat-SemiBold.ttf",
        ],
    },
    "sans": {
        "filename": "Montserrat-Medium.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Montserrat:500",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/montserrat/static/Montserrat-Medium.ttf",
        ],
    },
    "script": {
        "filename": "Allura-Regular.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Allura",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/allura/Allura-Regular.ttf",
        ],
    },
    "script_alt": {
        "filename": "GreatVibes-Regular.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Great+Vibes",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/greatvibes/GreatVibes-Regular.ttf",
        ],
    },
}


def ensure_font_file(role: str):
    os.makedirs(FONTS_DIR, exist_ok=True)
    spec = FONT_SPECS.get(role)
    if not spec:
        return None
    local_path = os.path.join(FONTS_DIR, spec["filename"])
    if os.path.exists(local_path) and os.path.getsize(local_path) > 5000:
        return local_path

    try:
        css_resp = requests.get(spec["css_url"], timeout=15)
        if css_resp.status_code == 200:
            m = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+\.ttf)\)", css_resp.text)
            if m:
                ttf_resp = requests.get(m.group(1), timeout=20)
                if ttf_resp.status_code == 200 and len(ttf_resp.content) > 5000:
                    with open(local_path, "wb") as f:
                        f.write(ttf_resp.content)
                    ImageFont.truetype(local_path, 24)
                    return local_path
    except Exception:
        pass

    for url in spec.get("fallback_urls", []):
        try:
            r = requests.get(url, timeout=20)
            if r.status_code == 200 and len(r.content) > 5000:
                with open(local_path, "wb") as f:
                    f.write(r.content)
                ImageFont.truetype(local_path, 24)
                return local_path
        except Exception:
            continue
    return None


def load_font(size: int, role: str = "sans"):
    fpath = ensure_font_file(role)
    if fpath:
        try:
            return ImageFont.truetype(fpath, size)
        except Exception:
            pass

    local_fallbacks = {
        "serif_bold": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        ],
        "serif_italic": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ],
        "sans_bold": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ],
        "sans": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ],
        "script": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        ],
        "script_alt": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        ],
    }
    for path in local_fallbacks.get(role, local_fallbacks["sans"]):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def extract_sheet_id(url: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9-_]+)", url)
    if not m:
        raise ValueError("SHEET_URL valid Google Sheet link nahi hai.")
    return m.group(1)


def load_sheet_tab(sheet_id: str, tab_name: str) -> pd.DataFrame:
    csv_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={quote(tab_name)}"
    r = requests.get(csv_url, timeout=30)
    r.raise_for_status()
    if r.text.lstrip().startswith("<"):
        raise RuntimeError(
            f"Tab '{tab_name}' read nahi hua. Sheet ka Manage Access 'Anyone with the link (Viewer)' set karo."
        )
    return pd.read_csv(StringIO(r.text)).fillna("")


def load_history() -> dict:
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("posted_images", [])
                data.setdefault("posted_image_dates", {})
                data.setdefault("posted_product_dates", {})
                data.setdefault("posted_videos", [])
                data.setdefault("posted_custom_videos", [])
                data.setdefault("last_prefix", "")
                data.setdefault("last_video_date", "")
                data.setdefault("template_index", 0)
                return data
        except Exception:
            pass
    return {
        "posted_images": [],
        "posted_image_dates": {},
        "posted_product_dates": {},
        "posted_videos": [],
        "posted_custom_videos": [],
        "last_prefix": "",
        "last_video_date": "",
        "template_index": 0,
    }


def save_history(history: dict):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


def list_arena_images():
    files = []
    for p in sorted(glob.glob("assets/arena/*")):
        if os.path.isfile(p) and p.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            files.append(p.replace("\\", "/"))
    return files


def list_custom_videos():
    files = []
    if os.path.isdir(CUSTOM_VIDEO_DIR):
        for p in sorted(glob.glob(f"{CUSTOM_VIDEO_DIR}/*")):
            if os.path.isfile(p) and p.lower().endswith((".mp4", ".mov")):
                files.append(p.replace("\\", "/"))
    return files


def get_prefix(rel_path: str) -> str:
    fname = os.path.basename(rel_path).lower()
    for prefix in CATEGORY_ORDER:
        if fname.startswith(prefix):
            return prefix
    return "office"


def infer_category_from_filename(rel_path: str):
    prefix = get_prefix(rel_path)
    return PREFIX_TO_CATEGORY.get(prefix, ("Quiet Luxury Office", "Quiet Luxury Office Outfits"))


def days_since(date_str: str, today_dt: datetime) -> int:
    if not date_str:
        return 999
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=IST)
        return max(0, (today_dt - dt).days)
    except Exception:
        return 999


def pick_next_round_robin(candidates: list, last_prefix: str):
    if not candidates:
        return None
    if last_prefix in CATEGORY_ORDER:
        start_idx = (CATEGORY_ORDER.index(last_prefix) + 1) % len(CATEGORY_ORDER)
    else:
        start_idx = 0
    rotated = CATEGORY_ORDER[start_idx:] + CATEGORY_ORDER[:start_idx]
    for pref in rotated:
        for img in candidates:
            if get_prefix(img) == pref:
                return img
    return candidates[0]


def get_fresh_candidates_with_cooldown(all_images: list, history: dict, today_dt: datetime):
    """
    14-day hard duplicate lock:
    1) Never-posted images first.
    2) If all images were posted once, recycle ONLY images posted >= 14 days ago (oldest first).
    """
    posted_set = set(history.get("posted_images", []))
    date_map = history.get("posted_image_dates", {})

    never_posted = [p for p in all_images if p not in posted_set]
    if never_posted:
        return never_posted

    cooled_down = [
        p for p in all_images
        if days_since(date_map.get(p, ""), today_dt) >= DUPLICATE_COOLDOWN_DAYS
    ]
    if cooled_down:
        cooled_down.sort(key=lambda p: date_map.get(p, "2000-01-01"))
        return cooled_down

    sorted_oldest = sorted(all_images, key=lambda p: date_map.get(p, "2000-01-01"))
    return sorted_oldest[:3] if sorted_oldest else []


def extract_palette_swatches(pil_img: Image.Image, n_colors: int = 4):
    """Extracts 4 cohesive outfit colors (avoiding extreme pure white/black) for magazine swatches."""
    small = pil_img.resize((80, 120)).convert("RGB")
    quant = small.quantize(colors=10, method=Image.Quantize.MEDIANCUT).convert("RGB")
    colors = sorted(quant.getcolors(maxcolors=256) or [], reverse=True)
    picked = []
    for _, rgb in colors:
        lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
        if lum < 22 or lum > 246:
            continue
        if all(sum(abs(a - b) for a, b in zip(rgb, ex)) > 48 for ex in picked):
            picked.append(rgb)
        if len(picked) >= n_colors:
            break
    defaults = [(30, 25, 22), (140, 98, 57), (214, 198, 178), (242, 235, 224)]
    while len(picked) < n_colors:
        picked.append(defaults[len(picked)])
    return picked


def fit_top_safe(base: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Fits to target box with top-bias (0.5, 0.16) so faces/heads are NEVER cropped."""
    return ImageOps.fit(base, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.16))


def fit_video_no_head_shoe_crop(base: Image.Image, W: int = 1080, H: int = 1920) -> Image.Image:
    """Fits to 1080x1920 vertical video WITHOUT cutting head/hair or shoes."""
    orig_w, orig_h = base.size
    src_ratio = orig_w / max(orig_h, 1)
    dst_ratio = W / H
    if src_ratio >= dst_ratio:
        return ImageOps.fit(base, (W, H), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    bg = ImageOps.fit(base, (W, H), method=Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(28))
    fg = ImageOps.contain(base, (W, H), method=Image.Resampling.LANCZOS)
    bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    return bg


def find_empty_side_zone(pil_img: Image.Image):
    W, H = pil_img.size
    arr = np.asarray(pil_img.convert("RGB"), dtype=np.float32)
    gray = pil_img.convert("L")
    edges = np.asarray(gray.filter(ImageFilter.FIND_EDGES), dtype=np.float32) / 255.0

    ycbcr = np.asarray(pil_img.convert("YCbCr"), dtype=np.float32)
    cb, cr = ycbcr[:, :, 1], ycbcr[:, :, 2]
    skin_mask = ((cb >= 80) & (cb <= 125) & (cr >= 135) & (cr <= 170)).astype(np.float32)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]

    candidates = [
        ("bottom_left",  (int(W * 0.04), int(H * 0.68), int(W * 0.36), int(H * 0.92)), "left",  0.00),
        ("bottom_right", (int(W * 0.64), int(H * 0.68), int(W * 0.96), int(H * 0.92)), "right", 0.02),
        ("top_left",     (int(W * 0.04), int(H * 0.06), int(W * 0.36), int(H * 0.28)), "left",  0.03),
        ("top_right",    (int(W * 0.64), int(H * 0.06), int(W * 0.96), int(H * 0.28)), "right", 0.03),
        ("mid_left",     (int(W * 0.03), int(H * 0.38), int(W * 0.34), int(H * 0.62)), "left",  0.06),
        ("mid_right",    (int(W * 0.66), int(H * 0.38), int(W * 0.97), int(H * 0.62)), "right", 0.06),
    ]

    best = None
    best_cost = 1e9
    for name, (x1, y1, x2, y2), align, bias in candidates:
        e_mean = float(edges[y1:y2, x1:x2].mean())
        l_std = float(lum[y1:y2, x1:x2].std()) / 255.0
        s_frac = float(skin_mask[y1:y2, x1:x2].mean())
        cost = (e_mean * 2.5) + (l_std * 0.9) + (s_frac * 3.5) + bias
        if cost < best_cost:
            best_cost = cost
            mean_lum = float(lum[y1:y2, x1:x2].mean())
            best = (name, (x1, y1, x2, y2), align, mean_lum > 188.0)
    return best


def draw_soft_handwritten_block(
    canvas: Image.Image,
    zone_box: tuple,
    align: str,
    is_bright_bg: bool,
    kicker: str,
    script_lines: list,
    sub_line: str,
    script_role: str = "script",
    scale_factor: float = 1.0,
) -> Image.Image:
    """Used by the luxury daily video renderer."""
    W, H = canvas.size
    x1, y1, x2, y2 = zone_box
    box_w = x2 - x1

    f_kicker = load_font(max(13, int(16 * scale_factor)), role="sans_bold")
    f_sub = load_font(max(14, int(18 * scale_factor)), role="serif_italic")

    probe_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    script_size = max(46, int(68 * scale_factor))
    f_script = load_font(script_size, role=script_role)
    while script_size > int(34 * scale_factor):
        f_script = load_font(script_size, role=script_role)
        max_w = max(
            (probe_draw.textbbox((0, 0), ln, font=f_script)[2] for ln in script_lines),
            default=0,
        )
        if max_w <= box_w - 6:
            break
        script_size -= 3

    if is_bright_bg:
        main_col = (28, 22, 18, 250)
        accent_col = (128, 86, 46, 245)
        sub_col = (56, 46, 38, 235)
        glow_col = (255, 252, 246, 130)
        shadow_col = (255, 252, 246, 150)
    else:
        main_col = (252, 248, 242, 255)
        accent_col = (238, 212, 174, 250)
        sub_col = (242, 234, 224, 240)
        glow_col = (16, 12, 10, 110)
        shadow_col = (14, 10, 8, 175)

    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)
    pad_x = int(20 * scale_factor)
    pad_y = int(16 * scale_factor)
    gdraw.ellipse([x1 - pad_x, y1 - pad_y, x2 + pad_x, y2 + pad_y], fill=glow_col)
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(int(48 * scale_factor)))

    txt_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(txt_layer)
    sdraw = ImageDraw.Draw(sh_layer)

    anchor = "lm" if align == "left" else "rm"
    ax = x1 + int(6 * scale_factor) if align == "left" else x2 - int(6 * scale_factor)

    line_step = int(script_size * 0.96)
    total_h = int(26 * scale_factor) + len(script_lines) * line_step + int(40 * scale_factor)
    y_curr = y1 + max(10, (y2 - y1 - total_h) // 2)

    def put_text(x, y, text, font, fill):
        sdraw.text((x + 2, y + 3), text, font=font, fill=shadow_col, anchor=anchor)
        tdraw.text((x, y), text, font=font, fill=fill, anchor=anchor)

    line_w = int(48 * scale_factor)
    lx1 = ax if align == "left" else ax - line_w
    lx2 = ax + line_w if align == "left" else ax
    tdraw.line([(lx1, y_curr), (lx2, y_curr)], fill=accent_col, width=max(1, int(2 * scale_factor)))
    y_curr += int(20 * scale_factor)

    put_text(ax, y_curr, kicker.upper(), f_kicker, accent_col)
    y_curr += int(42 * scale_factor)

    for ln in script_lines:
        put_text(ax, y_curr, ln, f_script, main_col)
        y_curr += line_step

    y_curr += int(10 * scale_factor)
    put_text(ax, y_curr, sub_line, f_sub, sub_col)

    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(int(4 * scale_factor)))
    out = canvas.convert("RGBA")
    out = Image.alpha_composite(out, glow_layer)
    out = Image.alpha_composite(out, sh_layer)
    out = Image.alpha_composite(out, txt_layer)
    return out.convert("RGB")


# =====================================================================
# V3 VIRAL PIN ENGINE — 3 HIGH-READABILITY, HIGH-SAVE EDITORIAL LAYOUTS
# Optimal Pinterest 2:3 ratio (1000 x 1500), 1-second mobile readability
# =====================================================================

def fit_headline_font(lines: list, max_w: int, start_size: int = 62, min_size: int = 36, role: str = "serif_bold"):
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    sz = start_size
    font = load_font(sz, role=role)
    while sz > min_size:
        font = load_font(sz, role=role)
        widest = max((probe.textbbox((0, 0), ln, font=font)[2] for ln in lines), default=0)
        if widest <= max_w:
            break
        sz -= 2
    return font, sz


def render_layout_magazine_split(image_path: str, category: str, headline: str, pid: str, out_path: str):
    """Layout 0: Top 72% crisp photo (zero face crop) + Bottom 28% Warm Ivory Magazine Strip."""
    W, H = 1000, 1500
    photo_h = 1070
    base = Image.open(image_path).convert("RGB")
    photo = fit_top_safe(base, W, photo_h)
    swatches = extract_palette_swatches(photo, 4)

    canvas = Image.new("RGB", (W, H), (250, 247, 242))
    canvas.paste(photo, (0, 0))

    # Top subtle floating brand pill (high trust, clean)
    f_brand = load_font(18, role="sans_bold")
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle([32, 28, 302, 68], radius=20, fill=(24, 19, 16, 175))
    od.text((167, 48), "ARENA. STUDIOAURA", font=f_brand, fill=(252, 248, 242, 255), anchor="mm")

    badge_txt = "✦ HOLIDAY PICK" if pid in HOLIDAY_PRIORITY_IDS else f"LOOK {pid}"
    od.rounded_rectangle([W - 216, 28, W - 32, 68], radius=20, fill=(250, 247, 242, 232))
    od.text((W - 124, 48), badge_txt, font=f_brand, fill=(24, 19, 16, 255), anchor="mm")
    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    # Editorial hairline divider + color palette dots overlapping seam cleanly
    draw.line([(0, photo_h), (W, photo_h)], fill=(224, 212, 196), width=3)

    swatch_r = 16
    gap = 46
    start_sx = W // 2 - int(1.5 * gap)
    draw.rounded_rectangle(
        [start_sx - 34, photo_h - 26, start_sx + 3 * gap + 34, photo_h + 26],
        radius=26,
        fill=(250, 247, 242),
        outline=(224, 212, 196),
        width=2,
    )
    for i, col in enumerate(swatches):
        cx = start_sx + i * gap
        draw.ellipse([cx - swatch_r, photo_h - swatch_r, cx + swatch_r, photo_h + swatch_r], fill=col, outline=(255, 255, 255), width=2)

    seo = CATEGORY_SEO.get(category, CATEGORY_SEO["Quiet Luxury Office"])
    f_kicker = load_font(20, role="sans_bold")
    f_sub = load_font(22, role="sans")
    f_cta = load_font(22, role="sans_bold")

    y = photo_h + 56
    draw.text((W // 2, y), seo["kicker"], font=f_kicker, fill=(140, 98, 57), anchor="mm")

    wrapped = textwrap.wrap(headline, width=22)[:2]
    f_head, h_sz = fit_headline_font(wrapped, max_w=W - 100, start_size=62, min_size=40, role="serif_bold")
    y += 56 if len(wrapped) == 2 else 74
    for ln in wrapped:
        draw.text((W // 2, y), ln, font=f_head, fill=(26, 20, 16), anchor="mm")
        y += int(h_sz * 1.12)

    sub_y = H - 122
    draw.text((W // 2, sub_y), "Verified India & US Shopping Links  •  Tap To Save", font=f_sub, fill=(108, 98, 88), anchor="mm")

    cta_text = f"SHOP LOOK {pid}  →"
    cta_w, cta_h = 330, 58
    cx1 = (W - cta_w) // 2
    cy1 = H - 84
    draw.rounded_rectangle([cx1, cy1, cx1 + cta_w, cy1 + cta_h], radius=29, fill=(26, 20, 16))
    draw.text((W // 2, cy1 + cta_h // 2), cta_text, font=f_cta, fill=(252, 248, 242), anchor="mm")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    canvas.save(out_path, "JPEG", quality=94)
    print(f"  -> V3 Magazine Split Pin saved: {out_path}")


def render_layout_four_look_collage(primary_img: str, all_images: list, category: str, pid: str, out_path: str):
    """Layout 1: Viral 2x2 4-Look Capsule Collage with Luxury Center Ribbon (3x-5x higher Pinterest Saves)."""
    W, H = 1000, 1500
    pad = 14
    tile_w = (W - 3 * pad) // 2
    tile_h = (H - 3 * pad) // 2

    primary_pref = get_prefix(primary_img)
    same_pref = [p for p in all_images if p != primary_img and get_prefix(p) == primary_pref]
    other_pref = [p for p in all_images if p != primary_img and get_prefix(p) != primary_pref]
    tile_paths = [primary_img] + (same_pref + other_pref)[:3]
    while len(tile_paths) < 4:
        tile_paths.append(primary_img)

    canvas = Image.new("RGB", (W, H), (250, 247, 242))
    coords = [
        (pad, pad),
        (pad * 2 + tile_w, pad),
        (pad, pad * 2 + tile_h),
        (pad * 2 + tile_w, pad * 2 + tile_h),
    ]
    for path, (tx, ty) in zip(tile_paths, coords):
        im = Image.open(path).convert("RGB")
        fitted = fit_top_safe(im, tile_w, tile_h)
        canvas.paste(fitted, (tx, ty))

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    band_h = 310
    by1 = (H - band_h) // 2
    by2 = by1 + band_h

    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([54, by1 + 8, W - 54, by2 + 12], radius=24, fill=(18, 13, 10, 130))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))

    od.rounded_rectangle([54, by1, W - 54, by2], radius=24, fill=(250, 247, 242, 246), outline=(196, 174, 146, 255), width=2)
    od.rounded_rectangle([66, by1 + 12, W - 66, by2 - 12], radius=16, outline=(224, 212, 196, 210), width=1)

    seo = CATEGORY_SEO.get(category, CATEGORY_SEO["Quiet Luxury Office"])
    f_kicker = load_font(20, role="sans_bold")
    f_sub = load_font(22, role="sans")
    f_cta = load_font(21, role="sans_bold")

    od.text((W // 2, by1 + 52), f"✦  {seo['kicker']}  ✦", font=f_kicker, fill=(140, 98, 57, 255), anchor="mm")

    c_lines = textwrap.wrap(seo["collage_title"], width=22)[:2]
    f_head, h_sz = fit_headline_font(c_lines, max_w=W - 170, start_size=60, min_size=40, role="serif_bold")
    hy = by1 + (116 if len(c_lines) == 2 else 136)
    for ln in c_lines:
        od.text((W // 2, hy), ln, font=f_head, fill=(24, 19, 16, 255), anchor="mm")
        hy += int(h_sz * 1.08)

    od.text((W // 2, by2 - 96), seo["collage_sub"], font=f_sub, fill=(92, 82, 72, 255), anchor="mm")

    cta_w, cta_h = 370, 52
    cx1 = (W - cta_w) // 2
    cy1 = by2 - 70
    od.rounded_rectangle([cx1, cy1, cx1 + cta_w, cy1 + cta_h], radius=26, fill=(24, 19, 16, 255))
    od.text((W // 2, cy1 + cta_h // 2), "SHOP THE CAPSULE  →", font=f_cta, fill=(252, 248, 242, 255), anchor="mm")

    od.rounded_rectangle([W // 2 - 140, H - 56, W // 2 + 140, H - 18], radius=19, fill=(24, 19, 16, 195))
    od.text((W // 2, H - 37), "ARENA. STUDIOAURA", font=load_font(17, role="sans_bold"), fill=(252, 248, 242, 255), anchor="mm")

    out = Image.alpha_composite(Image.alpha_composite(canvas.convert("RGBA"), shadow), overlay).convert("RGB")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    out.save(out_path, "JPEG", quality=94)
    print(f"  -> V3 4-Look Collage Pin saved: {out_path}")


def render_layout_bold_magazine_cover(image_path: str, category: str, headline: str, pid: str, out_path: str):
    """Layout 2: Full-Bleed Editorial Cover with Top Masthead + High-Contrast Bottom Gradient."""
    W, H = 1000, 1500
    base = Image.open(image_path).convert("RGB")
    canvas = fit_top_safe(base, W, H).convert("RGBA")

    grad = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad)
    for y in range(0, 210):
        alpha = int(155 * ((1 - y / 210) ** 1.6))
        gdraw.line([(0, y), (W, y)], fill=(18, 13, 10, alpha))
    for y in range(H - 520, H):
        t = (y - (H - 520)) / 520.0
        alpha = int(228 * (t ** 1.45))
        gdraw.line([(0, y), (W, y)], fill=(18, 13, 10, alpha))

    out = Image.alpha_composite(canvas, grad)
    draw = ImageDraw.Draw(out)

    f_mast = load_font(34, role="serif_bold")
    f_sub_top = load_font(16, role="sans_bold")
    draw.text((W // 2, 54), "ARENA. STUDIOAURA", font=f_mast, fill=(252, 248, 242, 248), anchor="mm")
    draw.text((W // 2, 88), "THE 2026 QUIET LUXURY LOOKBOOK", font=f_sub_top, fill=(240, 214, 174, 235), anchor="mm")

    seo = CATEGORY_SEO.get(category, CATEGORY_SEO["Quiet Luxury Office"])
    f_kicker = load_font(21, role="sans_bold")
    f_sub = load_font(22, role="sans")
    f_cta = load_font(22, role="sans_bold")

    wrapped = textwrap.wrap(headline, width=20)[:2]
    f_head, h_sz = fit_headline_font(wrapped, max_w=W - 110, start_size=68, min_size=44, role="serif_bold")

    kicker_txt = f"✦  HOLIDAY BESTSELLER  •  LOOK {pid}" if pid in HOLIDAY_PRIORITY_IDS else f"✦  {seo['kicker']}  •  {pid}"
    y = H - (355 if len(wrapped) == 2 else 305)
    draw.text((W // 2, y), kicker_txt, font=f_kicker, fill=(243, 213, 165, 255), anchor="mm")

    y += 58
    for ln in wrapped:
        draw.text((W // 2, y), ln, font=f_head, fill=(255, 252, 248, 255), anchor="mm")
        y += int(h_sz * 1.12)

    draw.text((W // 2, H - 144), "Save For Outfit Inspo  •  Direct India & US Links", font=f_sub, fill=(235, 226, 214, 240), anchor="mm")

    cta_w, cta_h = 340, 60
    cx1 = (W - cta_w) // 2
    cy1 = H - 102
    draw.rounded_rectangle([cx1, cy1, cx1 + cta_w, cy1 + cta_h], radius=30, fill=(250, 247, 242, 248))
    draw.text((W // 2, cy1 + cta_h // 2), f"SHOP LOOK {pid}  →", font=f_cta, fill=(24, 19, 16, 255), anchor="mm")

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    out.convert("RGB").save(out_path, "JPEG", quality=94)
    print(f"  -> V3 Bold Magazine Cover Pin saved: {out_path}")


def render_pin_image_v3(image_path: str, all_images: list, category: str, title: str, pid: str, out_path: str, template_idx: int = 0):
    short_head = title.split("|")[0].strip() if "|" in title else title
    mode = template_idx % 3
    if mode == 0:
        render_layout_magazine_split(image_path, category, short_head, pid, out_path)
    elif mode == 1:
        render_layout_four_look_collage(image_path, all_images, category, pid, out_path)
    else:
        render_layout_bold_magazine_cover(image_path, category, short_head, pid, out_path)


def render_single_image_luxury_video(image_path: str, category: str, title: str, pid: str, out_mp4: str):
    W, H = 1080, 1920
    os.makedirs(os.path.dirname(out_mp4), exist_ok=True)
    base = Image.open(image_path).convert("RGB")
    fitted = fit_video_no_head_shoe_crop(base, W, H)

    zone_name, zone_box, align, is_bright = find_empty_side_zone(fitted)
    short_title = title.split("|")[0].strip() if "|" in title else title
    wrapped_title = textwrap.wrap(short_title, width=13)[:2]
    q_title, q_body = LUXURY_VIDEO_QUOTES.get(
        category, ("Quiet Luxury", "Timeless silhouettes for everyday elegance.")
    )

    f1 = f"{out_mp4}_s1.jpg"
    f2 = f"{out_mp4}_s2.jpg"
    f3 = f"{out_mp4}_s3.jpg"

    s1 = draw_soft_handwritten_block(
        fitted,
        zone_box=zone_box,
        align=align,
        is_bright_bg=is_bright,
        kicker=f"✦  Capsule Look {pid}",
        script_lines=["Arena.", "StudioAura"],
        sub_line=category,
        script_role="script",
        scale_factor=1.06,
    )
    s1.save(f1, "JPEG", quality=94)

    s2 = draw_soft_handwritten_block(
        fitted,
        zone_box=zone_box,
        align=align,
        is_bright_bg=is_bright,
        kicker="✦  Style Note",
        script_lines=textwrap.wrap(q_title, width=13)[:2],
        sub_line=q_body,
        script_role="script_alt",
        scale_factor=1.05,
    )
    s2.save(f2, "JPEG", quality=94)

    s3 = draw_soft_handwritten_block(
        fitted,
        zone_box=zone_box,
        align=align,
        is_bright_bg=is_bright,
        kicker=f"✦  Shop Look {pid}",
        script_lines=wrapped_title,
        sub_line="Tap link to shop  →",
        script_role="script",
        scale_factor=1.06,
    )
    s3.save(f3, "JPEG", quality=94)

    d1, d2, d3 = 2.6, 3.4, 3.5
    tr = 0.6
    off1 = round(d1 - tr, 3)
    off2 = round(d1 + d2 - 2 * tr, 3)
    total_dur = round(d1 + d2 + d3 - 2 * tr, 3)

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-t", str(d1), "-framerate", "30", "-i", f1,
        "-loop", "1", "-t", str(d2), "-framerate", "30", "-i", f2,
        "-loop", "1", "-t", str(d3), "-framerate", "30", "-i", f3,
    ]

    has_music = os.path.exists(MUSIC_FILE)
    if has_music:
        cmd.extend(["-stream_loop", "-1", "-i", MUSIC_FILE])

    fc = (
        "[0:v]scale=1080:1920,setsar=1,fps=30,settb=1/30,format=yuv420p[v0];"
        "[1:v]scale=1080:1920,setsar=1,fps=30,settb=1/30,format=yuv420p[v1];"
        "[2:v]scale=1080:1920,setsar=1,fps=30,settb=1/30,format=yuv420p[v2];"
        f"[v0][v1]xfade=transition=fade:duration={tr}:offset={off1}[x1];"
        f"[x1][v2]xfade=transition=fade:duration={tr}:offset={off2}[vout]"
    )

    cmd.extend(["-filter_complex", fc, "-map", "[vout]"])

    if has_music:
        fade_out_start = max(0.0, round(total_dur - 1.0, 2))
        cmd.extend([
            "-map", "3:a",
            "-af", f"afade=t=in:st=0:d=0.5,afade=t=out:st={fade_out_start}:d=1.0",
            "-c:a", "aac", "-b:a", "128k",
            "-t", str(total_dur),
        ])

    cmd.extend([
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        out_mp4,
    ])
    subprocess.run(cmd, check=True)

    for tmp in (f1, f2, f3):
        if os.path.exists(tmp):
            os.remove(tmp)


def build_mode():
    sheet_id = extract_sheet_id(SHEET_URL)
    print("Syncing Google Sheet Product_Vault...")
    vault_df = load_sheet_tab(sheet_id, "Product_Vault")

    products = []
    img_to_product = {}
    cat_to_products = {}

    for _, row in vault_df.iterrows():
        pid = str(row.get("Product_ID", "")).strip()
        if not pid:
            continue
        item = {k: str(v).strip() for k, v in row.items()}
        img_url = item.get("Product_Image_URL", "")
        if not img_url.startswith("http"):
            default_local = CATEGORY_DEFAULT_IMAGE.get(item.get("Category", ""), "")
            if default_local and os.path.exists(default_local) and REPO_RAW_BASE:
                item["Product_Image_URL"] = REPO_RAW_BASE + default_local
            else:
                item["Product_Image_URL"] = ""
        if item.get("Global_Affiliate_URL", "") == "PASTE_GLOBAL_LINK":
            item["Global_Affiliate_URL"] = ""
        if item.get("India_Affiliate_URL", "") == "PASTE_INDIA_LINK":
            item["India_Affiliate_URL"] = ""
        products.append(item)

        fname = item["Product_Image_URL"].split("/")[-1].lower()
        if fname:
            img_to_product[fname] = item
        cat_to_products.setdefault(item.get("Category", ""), []).append(item)

    with open("products.json", "w", encoding="utf-8") as f:
        json.dump(products, f, indent=2, ensure_ascii=False)
    print(f"Saved products.json ({len(products)} products).")

    all_images = list_arena_images()
    history = load_history()
    now_ist = datetime.now(IST)
    today_ist = now_ist.strftime("%Y-%m-%d")
    slot_stamp = now_ist.strftime("%H%M")

    fresh_for_image = get_fresh_candidates_with_cooldown(all_images, history, now_ist)
    posted_vids = set(history.get("posted_videos", []))
    posted_custom_vids = set(history.get("posted_custom_videos", []))
    fresh_for_video = [p for p in all_images if p not in posted_vids] or all_images[:]
    fresh_custom_vids = [v for v in list_custom_videos() if v not in posted_custom_vids]

    out_dir = os.path.join("generated", today_ist)
    os.makedirs(out_dir, exist_ok=True)
    manifest = []

    def match_metadata(rel_path: str, is_collage: bool = False):
        fname = os.path.basename(rel_path).lower()
        prod = img_to_product.get(fname)
        if prod:
            cat = prod.get("Category", "Quiet Luxury Office")
            board = prod.get("Pinterest_Board", "Quiet Luxury Office Outfits")
            pid = prod.get("Product_ID", "P01")
            hook = prod.get("Hook_Headline", prod.get("Product_Title", "Quiet Luxury Edit"))
            prod_title = prod.get("Product_Title", "")
        else:
            cat, board = infer_category_from_filename(rel_path)
            cat_prods = cat_to_products.get(cat, products)
            holiday_match = [x for x in cat_prods if x.get("Product_ID") in HOLIDAY_PRIORITY_IDS]
            prod = holiday_match[0] if holiday_match else (cat_prods[0] if cat_prods else {})
            pid = prod.get("Product_ID", "P01")
            hook = prod.get("Hook_Headline", f"{cat} Capsule")
            prod_title = prod.get("Product_Title", f"{cat} Essentials")

        seo = CATEGORY_SEO.get(cat, CATEGORY_SEO["Quiet Luxury Office"])
        if is_collage:
            pin_title = f"{seo['collage_title']} | {seo['seo_suffix']}"[:98]
            headline_for_img = seo["collage_title"]
        else:
            raw_title = f"{prod_title} | {seo['seo_suffix']}" if prod_title else f"{hook} | {seo['seo_suffix']}"
            pin_title = raw_title[:98]
            headline_for_img = prod_title if prod_title else hook

        desc = (
            f"Save this {cat} inspiration! {headline_for_img} — curated for effortless, modest old-money styling. "
            f"Tap Visit Site to shop Look {pid} plus matching capsule pieces (Verified Amazon US & India links). "
            f"Keywords: {seo['keywords']}. "
            f"As an Amazon Associate, we earn from qualifying purchases. {seo['hashtags']}"
        )[:490]

        dest_url = f"{SITE_BASE_URL}#{pid}"
        return pid, cat, board, pin_title, headline_for_img, desc, dest_url, seo

    for idx in range(1, PINS_PER_RUN + 1):
        img_path = pick_next_round_robin(fresh_for_image, history.get("last_prefix", ""))
        if not img_path:
            break
        fresh_for_image.remove(img_path)

        tpl_idx = int(history.get("template_index", 0))
        is_collage = (tpl_idx % 3 == 1)
        pid, cat, board, pin_title, img_headline, desc, dest_url, seo = match_metadata(img_path, is_collage=is_collage)
        qid = f"{today_ist}-{slot_stamp}-IMG-{idx:02d}"
        rel_out = f"generated/{today_ist}/{qid}.jpg"

        render_pin_image_v3(img_path, all_images, cat, img_headline, pid, rel_out, template_idx=tpl_idx)

        if img_path not in history["posted_images"]:
            history["posted_images"].append(img_path)
        history["posted_image_dates"][img_path] = today_ist
        history["posted_product_dates"][pid] = today_ist
        history["last_prefix"] = get_prefix(img_path)
        history["template_index"] = (tpl_idx + 1) % 3

        fb_hook = FB_HOOKS[tpl_idx % len(FB_HOOKS)]
        fb_caption = (
            f"{fb_hook}\n\n"
            f"✨ {img_headline}\n"
            f"Direct US & India shopping links are pinned in the first comment below 👇\n\n"
            f"{seo['hashtags']} #ArenaStudioAura"
        )
        fb_comment = f"🛍️ Shop Look {pid} & Complete The Outfit (US + India Verified Links): {dest_url}"

        manifest.append({
            "queue_id": qid,
            "post_date": today_ist,
            "pin_type": "IMAGE_PIN",
            "product_id": pid,
            "category": cat,
            "title": pin_title,
            "description": desc,
            "board": board,
            "destination_url": dest_url,
            "media_url": (REPO_RAW_BASE + rel_out) if REPO_RAW_BASE else rel_out,
            "fb_caption": fb_caption,
            "fb_comment": fb_comment,
            "local_file": rel_out,
            "source_photo": img_path,
        })
        print(f"Generated V3 IMAGE_PIN (layout={tpl_idx % 3}): {rel_out} -> Board: {board}")

    if ENABLE_AUTO_VIDEO and history.get("last_video_date", "") != today_ist:
        if fresh_custom_vids:
            cv = fresh_custom_vids[0]
            pid, cat, board, pin_title, img_headline, desc, dest_url, _ = match_metadata(cv, is_collage=False)
            history["posted_custom_videos"].append(cv)
            history["last_video_date"] = today_ist
            manifest.append({
                "queue_id": f"{today_ist}-CUSTOM-VID",
                "post_date": today_ist,
                "pin_type": "VIDEO_PIN",
                "product_id": pid,
                "category": cat,
                "title": pin_title,
                "description": desc,
                "board": board,
                "destination_url": dest_url,
                "media_url": (REPO_RAW_BASE + cv) if REPO_RAW_BASE else cv,
                "local_file": cv,
                "source_photo": cv,
            })
            print(f"Queued custom AI video: {cv}")
        else:
            vid_img = pick_next_round_robin(fresh_for_video, history.get("last_prefix", ""))
            if vid_img:
                pid, cat, board, pin_title, img_headline, desc, dest_url, _ = match_metadata(vid_img, is_collage=False)
                qid = f"{today_ist}-VID-01"
                rel_out = f"generated/{today_ist}/{qid}.mp4"
                render_single_image_luxury_video(vid_img, cat, img_headline, pid, rel_out)
                if vid_img not in history["posted_videos"]:
                    history["posted_videos"].append(vid_img)
                history["last_video_date"] = today_ist
                manifest.append({
                    "queue_id": qid,
                    "post_date": today_ist,
                    "pin_type": "VIDEO_PIN",
                    "product_id": pid,
                    "category": cat,
                    "title": pin_title,
                    "description": desc,
                    "board": board,
                    "destination_url": dest_url,
                    "media_url": (REPO_RAW_BASE + rel_out) if REPO_RAW_BASE else rel_out,
                    "local_file": rel_out,
                    "source_photo": vid_img,
                })
                print(f"Generated 1-Image Luxury Video: {rel_out} from {vid_img}")

    save_history(history)
    with open("generated/today_pins.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"Saved generated/today_pins.json ({len(manifest)} items). Remaining fresh candidates: {len(fresh_for_image)}")


def dispatch_mode():
    if not os.path.exists("generated/today_pins.json"):
        print("No generated/today_pins.json found.")
        return

    with open("generated/today_pins.json", "r", encoding="utf-8") as f:
        pins = json.load(f)

    if not pins:
        print("No new pins to dispatch.")
        return

    time.sleep(8)
    for pin in pins:
        if pin["pin_type"] == "IMAGE_PIN":
            if MAKE_WEBHOOK_URL:
                resp = requests.post(MAKE_WEBHOOK_URL, json=pin, timeout=30)
                print(f"Sent IMAGE_PIN {pin['queue_id']} ({pin['board']}) to Make.com -> HTTP {resp.status_code}")
            else:
                print(f"MAKE_WEBHOOK_URL not set. Skipping {pin['queue_id']}.")

        if pin["pin_type"] == "VIDEO_PIN":
            if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID and os.path.exists(pin.get("local_file", "")):
                caption = (
                    f"🎬 {pin['title']}\n\n"
                    f"📌 Board: {pin['board']}\n"
                    f"🔗 Link: {pin['destination_url']}\n\n"
                    f"{pin['description']}"
                )[:1020]
                tg_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendVideo"
                with open(pin["local_file"], "rb") as vf:
                    resp = requests.post(
                        tg_url,
                        data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption},
                        files={"video": vf},
                        timeout=90,
                    )
                print(f"Sent VIDEO_PIN {pin['queue_id']} to Telegram -> HTTP {resp.status_code}")
            else:
                print(f"Telegram not configured yet; video ready in GitHub: {pin['media_url']}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--build"
    if mode == "--dispatch":
        dispatch_mode()
    else:
        build_mode()
