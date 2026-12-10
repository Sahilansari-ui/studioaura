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

# 1 fresh image pin per run (12:00 PM IST & 7:30 PM IST = 7.5 hour gap)
PINS_PER_RUN = 1
ENABLE_AUTO_VIDEO = True
MUSIC_FILE = "assets/music/bg.mp3"
CUSTOM_VIDEO_DIR = "assets/videos"
FONTS_DIR = "assets/fonts"
HISTORY_FILE = "posted_history.json"
SITE_BASE_URL = "https://sahilansari-ui.github.io/studioaura/"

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

# Trending handwritten & editorial Google Fonts auto-downloaded cleanly
FONT_SPECS = {
    "script": {
        "filename": "Allura-Regular.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Allura",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/allura/Allura-Regular.ttf",
            "https://github.com/google/fonts/raw/main/ofl/greatvibes/GreatVibes-Regular.ttf",
        ],
    },
    "script_alt": {
        "filename": "GreatVibes-Regular.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Great+Vibes",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/greatvibes/GreatVibes-Regular.ttf",
            "https://github.com/google/fonts/raw/main/ofl/allura/Allura-Regular.ttf",
        ],
    },
    "serif_italic": {
        "filename": "CormorantGaramond-Italic.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Cormorant+Garamond:600italic",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/cormorantgaramond/CormorantGaramond-SemiBoldItalic.ttf",
        ],
    },
    "sans": {
        "filename": "Montserrat-Medium.ttf",
        "css_url": "https://fonts.googleapis.com/css?family=Montserrat:500",
        "fallback_urls": [
            "https://github.com/google/fonts/raw/main/ofl/montserrat/static/Montserrat-Medium.ttf",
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
        "script": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        ],
        "script_alt": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        ],
        "serif_italic": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ],
        "sans": [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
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


def pick_next_round_robin(fresh_images: list, last_prefix: str):
    if not fresh_images:
        return None
    if last_prefix in CATEGORY_ORDER:
        start_idx = (CATEGORY_ORDER.index(last_prefix) + 1) % len(CATEGORY_ORDER)
    else:
        start_idx = 0
    rotated = CATEGORY_ORDER[start_idx:] + CATEGORY_ORDER[:start_idx]
    for pref in rotated:
        for img in fresh_images:
            if get_prefix(img) == pref:
                return img
    return fresh_images[0]


def resize_zero_crop(base: Image.Image, target_w: int = 1000) -> Image.Image:
    """Keeps 100% of full original photo — ZERO head/hair crop, ZERO shoe crop."""
    orig_w, orig_h = base.size
    ratio = orig_h / max(orig_w, 1)
    clamped_ratio = max(1.20, min(1.78, ratio))
    target_h = int(round(target_w * clamped_ratio))
    if abs(ratio - clamped_ratio) < 0.02:
        return base.resize((target_w, target_h), Image.Resampling.LANCZOS)
    return ImageOps.fit(base, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.25))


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
    """
    Scans 6 peripheral negative-space zones (strictly LEFT 34% or RIGHT 34% margins)
    so the center column where the model stands/sits is 100% untouched.
    """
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
    """Floating borderless handwritten typography strictly inside the empty zone."""
    W, H = canvas.size
    x1, y1, x2, y2 = zone_box
    box_w = x2 - x1

    f_kicker = load_font(max(13, int(16 * scale_factor)), role="sans")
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


def render_pin_image(image_path: str, category: str, title: str, pid: str, out_path: str, template_idx: int = 0, price_tier: str = ""):
    base = Image.open(image_path).convert("RGB")
    canvas = resize_zero_crop(base, target_w=1000)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    zone_name, zone_box, align, is_bright = find_empty_side_zone(canvas)
    short_title = title.split("|")[0].strip() if "|" in title else title
    wrapped = textwrap.wrap(short_title, width=13)[:2]

    W, H = canvas.size
    x1, y1, x2, y2 = zone_box
    box_w = x2 - x1

    mode = template_idx % 2
    script_role = "script" if mode == 0 else "script_alt"
    kicker = f"✦  CURATED EDIT  •  {pid}" if mode == 0 else f"✦  VERIFIED FIND  •  {pid}"
    spec_text = f"Quiet Luxury  •  {price_tier}" if price_tier else "Curated Capsule  •  IN & US Links"
    cta_text = f"SHOP LOOK {pid}  →"

    f_kicker = load_font(15, role="sans")
    f_spec = load_font(15, role="sans")
    f_cta = load_font(15, role="sans")

    probe_draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    script_size = 64
    f_script = load_font(script_size, role=script_role)
    while script_size > 34:
        f_script = load_font(script_size, role=script_role)
        max_w = max((probe_draw.textbbox((0, 0), ln, font=f_script)[2] for ln in wrapped), default=0)
        if max_w <= box_w - 8:
            break
        script_size -= 3

    if is_bright:
        main_col, accent_col, spec_col = (24, 19, 16, 255), (132, 88, 46, 250), (52, 42, 35, 240)
        glow_col, shadow_col = (255, 252, 246, 150), (255, 252, 246, 165)
        pill_bg, pill_txt = (24, 19, 16, 232), (252, 248, 242, 255)
    else:
        main_col, accent_col, spec_col = (252, 248, 242, 255), (240, 214, 174, 255), (242, 235, 226, 245)
        glow_col, shadow_col = (14, 10, 8, 125), (12, 8, 6, 185)
        pill_bg, pill_txt = (252, 248, 242, 236), (24, 19, 16, 255)

    glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow_layer).ellipse([x1 - 24, y1 - 20, x2 + 24, y2 + 24], fill=glow_col)
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(48))

    txt_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    tdraw, sdraw = ImageDraw.Draw(txt_layer), ImageDraw.Draw(sh_layer)

    anchor = "lm" if align == "left" else "rm"
    ax = x1 + 6 if align == "left" else x2 - 6
    line_step = int(script_size * 0.94)
    total_h = 26 + 34 + len(wrapped) * line_step + 34 + 46
    y_curr = y1 + max(6, (y2 - y1 - total_h) // 2)

    def put_text(x, y, text, font, fill):
        sdraw.text((x + 2, y + 3), text, font=font, fill=shadow_col, anchor=anchor)
        tdraw.text((x, y), text, font=font, fill=fill, anchor=anchor)

    lw = 52
    tdraw.line([(ax if align == "left" else ax - lw, y_curr), (ax + lw if align == "left" else ax, y_curr)], fill=accent_col, width=2)
    y_curr += 20
    put_text(ax, y_curr, kicker, f_kicker, accent_col)
    y_curr += 40
    for ln in wrapped:
        put_text(ax, y_curr, ln, f_script, main_col)
        y_curr += line_step
    y_curr += 6
    put_text(ax, y_curr, spec_text, f_spec, spec_col)
    y_curr += 36

    tb = probe_draw.textbbox((0, 0), cta_text, font=f_cta)
    pill_w, pill_h = (tb[2] - tb[0]) + 34, 36
    px1 = ax if align == "left" else ax - pill_w
    tdraw.rounded_rectangle([px1, y_curr - pill_h // 2, px1 + pill_w, y_curr + pill_h // 2], radius=18, fill=pill_bg)
    tdraw.text((px1 + pill_w // 2, y_curr), cta_text, font=f_cta, fill=pill_txt, anchor="mm")

    wm_x, wm_anchor = (W - 32, "rm") if align == "left" else (32, "lm")
    sdraw.text((wm_x + 1, 38), "ARENA. STUDIOAURA", font=f_kicker, fill=(14, 10, 8, 160), anchor=wm_anchor)
    tdraw.text((wm_x, 36), "ARENA. STUDIOAURA", font=f_kicker, fill=(252, 248, 242, 225), anchor=wm_anchor)

    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(4))
    out = Image.alpha_composite(Image.alpha_composite(Image.alpha_composite(canvas.convert("RGBA"), glow_layer), sh_layer), txt_layer)
    out.convert("RGB").save(out_path, "JPEG", quality=94)
    print(f"  -> High-Trust Editorial Pin saved ({zone_name}, size={canvas.size})")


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
    posted_imgs = set(history.get("posted_images", []))
    posted_vids = set(history.get("posted_videos", []))
    posted_custom_vids = set(history.get("posted_custom_videos", []))

    fresh_for_image = [p for p in all_images if p not in posted_imgs]
    fresh_for_video = [p for p in all_images if p not in posted_vids]
    fresh_custom_vids = [v for v in list_custom_videos() if v not in posted_custom_vids]

    now_ist = datetime.now(IST)
    today_ist = now_ist.strftime("%Y-%m-%d")
    slot_stamp = now_ist.strftime("%H%M")
    out_dir = os.path.join("generated", today_ist)
    os.makedirs(out_dir, exist_ok=True)
    manifest = []

    def match_metadata(rel_path: str):
        fname = os.path.basename(rel_path).lower()
        prod = img_to_product.get(fname)
        if prod:
            cat = prod.get("Category", "Quiet Luxury Office")
            board = prod.get("Pinterest_Board", "Quiet Luxury Office Outfits")
            pid = prod.get("Product_ID", "P01")
            hook = prod.get("Hook_Headline", prod.get("Product_Title", "Quiet Luxury Edit"))
            title = f"{hook} | {prod.get('Product_Title', '')}".strip(" |")
        else:
            cat, board = infer_category_from_filename(rel_path)
            cat_prods = cat_to_products.get(cat, products)
            prod = cat_prods[0] if cat_prods else {}
            pid = prod.get("Product_ID", "P01")
            title = f"{cat} Capsule Inspiration | Arena StudioAura"
        desc = (
            f"Elevate your {cat} wardrobe with this curated StudioAura look. "
            f"Tap the link to shop exact & similar pieces (India & Global links available). "
            f"AI-assisted fashion lookbook | Affiliate links included. "
            f"#QuietLuxury #OldMoneyAesthetic #ModestFashion #StudioAura #CapsuleWardrobe"
        )
        dest_url = f"{SITE_BASE_URL}#{pid}"
        return pid, cat, board, title, desc, dest_url

    for idx in range(1, PINS_PER_RUN + 1):
        img_path = pick_next_round_robin(fresh_for_image, history.get("last_prefix", ""))
        if not img_path:
            break
        fresh_for_image.remove(img_path)
        pid, cat, board, title, desc, dest_url = match_metadata(img_path)
        qid = f"{today_ist}-{slot_stamp}-IMG-{idx:02d}"
        rel_out = f"generated/{today_ist}/{qid}.jpg"

        tpl_idx = int(history.get("template_index", 0))
        render_pin_image(img_path, cat, title, pid, rel_out, template_idx=tpl_idx)

        history["posted_images"].append(img_path)
        history["last_prefix"] = get_prefix(img_path)
        history["template_index"] = (tpl_idx + 1) % 2
        manifest.append({
            "queue_id": qid,
            "post_date": today_ist,
            "pin_type": "IMAGE_PIN",
            "product_id": pid,
            "category": cat,
            "title": title,
            "description": desc,
            "board": board,
            "destination_url": dest_url,
            "media_url": (REPO_RAW_BASE + rel_out) if REPO_RAW_BASE else rel_out,
            "fb_caption": f"Rate this {cat} look from 1 to 10 ✨\n\n{title}\n\nExact India & Global shopping links are pinned in the first comment below 👇\n\n#QuietLuxury #OldMoneyStyle #ModestFashion #CapsuleWardrobe #ArenaStudioAura",
            "fb_comment": f"🛍️ Shop Look {pid} (India & US Verified Links): {dest_url}",
            "local_file": rel_out,
            "source_photo": img_path,
        })
        print(f"Generated fresh IMAGE_PIN: {rel_out} -> Board: {board}")

    if ENABLE_AUTO_VIDEO and history.get("last_video_date", "") != today_ist:
        if fresh_custom_vids:
            cv = fresh_custom_vids[0]
            pid, cat, board, title, desc, dest_url = match_metadata(cv)
            history["posted_custom_videos"].append(cv)
            history["last_video_date"] = today_ist
            manifest.append({
                "queue_id": f"{today_ist}-CUSTOM-VID",
                "post_date": today_ist,
                "pin_type": "VIDEO_PIN",
                "product_id": pid,
                "category": cat,
                "title": title,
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
                pid, cat, board, title, desc, dest_url = match_metadata(vid_img)
                qid = f"{today_ist}-VID-01"
                rel_out = f"generated/{today_ist}/{qid}.mp4"
                render_single_image_luxury_video(vid_img, cat, title, pid, rel_out)
                history["posted_videos"].append(vid_img)
                history["last_video_date"] = today_ist
                manifest.append({
                    "queue_id": qid,
                    "post_date": today_ist,
                    "pin_type": "VIDEO_PIN",
                    "product_id": pid,
                    "category": cat,
                    "title": title,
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
    print(f"Saved generated/today_pins.json ({len(manifest)} items). Remaining fresh images: {len(fresh_for_image)}")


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
