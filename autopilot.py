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

import pandas as pd
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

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
        "THE OLD MONEY RULE",
        "Structured tailoring, neutral tones, zero loud logos.",
    ),
    "Evening & Date Chic": (
        "EFFORTLESS EVENING GRACE",
        "Fluid silhouettes & soft luster that command the room.",
    ),
    "Clean Athleisure": (
        "OFF-DUTY MODEL UNIFORM",
        "Sculpted neutrals designed for pilates to coffee runs.",
    ),
    "Luxury Bags & Accessories": (
        "THE FINISHING TOUCH",
        "One timeless accent elevates the entire capsule wardrobe.",
    ),
    "Minimal Everyday": (
        "LESS, BUT BETTER",
        "Crisp essentials built to wear effortlessly on repeat.",
    ),
}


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


def load_font(size: int, serif: bool = False):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        ]
        if serif
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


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


def render_pin_image(image_path: str, category: str, title: str, pid: str, out_path: str, template_idx: int = 0):
    W, H = 1000, 1500
    base = Image.open(image_path).convert("RGB")
    mode = template_idx % 3
    short_title = title.split("|")[0].strip() if "|" in title else title
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    if mode == 0:
        # Template 0: Vogue Ivory Frame (0% of photo covered)
        canvas = Image.new("RGB", (W, H), (248, 243, 236))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle([26, 26, W - 26, H - 26], outline=(218, 205, 188), width=2)

        f_brand = load_font(20, serif=False)
        draw.text((W // 2, 58), "ARENA. STUDIOAURA   •   CAPSULE EDIT", fill=(115, 98, 82), font=f_brand, anchor="mm")

        fitted = ImageOps.fit(base, (W - 116, 1140), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, (58, 92))

        f_cat = load_font(19, serif=False)
        f_title = load_font(38, serif=True)
        f_cta = load_font(18, serif=False)

        draw.text((W // 2, 1272), f"{category.upper()}  •  LOOK {pid}", fill=(140, 98, 57), font=f_cat, anchor="mm")
        wrapped = textwrap.wrap(short_title, width=32)[:2]
        y_c = 1322 if len(wrapped) == 2 else 1338
        for line in wrapped:
            draw.text((W // 2, y_c), line, fill=(28, 23, 19), font=f_title, anchor="mm")
            y_c += 44

        draw.rounded_rectangle([W // 2 - 155, 1412, W // 2 + 155, 1456], radius=22, fill=(28, 23, 19))
        draw.text((W // 2, 1434), "SHOP THE LOOKBOOK →", fill=(250, 247, 242), font=f_cta, anchor="mm")
        canvas.save(out_path, "JPEG", quality=93)

    elif mode == 1:
        # Template 1: Pure Clean Organic Photo (highest Pinterest save rate)
        canvas = ImageOps.fit(base, (W, H), method=Image.Resampling.LANCZOS)
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)

        f_small = load_font(17, serif=False)
        odraw.rounded_rectangle([W - 285, 34, W - 34, 76], radius=21, fill=(24, 20, 17, 135))
        odraw.text((W - 160, 55), f"STUDIOAURA • {pid}", fill=(250, 247, 242, 240), font=f_small, anchor="mm")

        final_img = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
        final_img.save(out_path, "JPEG", quality=93)

    else:
        # Template 2: Ultra-Slim Bottom Editorial Bar (keeps 82% of photo clear)
        canvas = ImageOps.fit(base, (W, H), method=Image.Resampling.LANCZOS)
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)

        start_y = int(H * 0.78)
        for y in range(start_y, H):
            ratio = max(0.0, (y - start_y) / max(H - start_y, 1))
            alpha = int(218 * (ratio ** 0.9))
            odraw.line([(0, y), (W, y)], fill=(20, 16, 13, alpha))

        f_cat = load_font(20, serif=False)
        f_title = load_font(40, serif=True)
        f_sub = load_font(18, serif=False)

        odraw.text((W // 2, int(H * 0.845)), f"{category.upper()}  •  ARENA STUDIOAURA", fill=(228, 198, 164, 255), font=f_cat, anchor="mm")
        wrapped = textwrap.wrap(short_title, width=28)[:2]
        y_c = int(H * 0.892)
        for line in wrapped:
            odraw.text((W // 2, y_c), line, fill=(250, 247, 242, 255), font=f_title, anchor="mm")
            y_c += 48
        odraw.text((W // 2, H - 42), f"TAP TO SHOP LOOK {pid}", fill=(235, 224, 212, 235), font=f_sub, anchor="mm")

        final_img = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
        final_img.save(out_path, "JPEG", quality=93)


def render_single_image_luxury_video(image_path: str, category: str, title: str, pid: str, out_mp4: str):
    W, H = 1080, 1920
    os.makedirs(os.path.dirname(out_mp4), exist_ok=True)
    base = Image.open(image_path).convert("RGB")
    fitted = ImageOps.fit(base, (W, H), method=Image.Resampling.LANCZOS)

    short_title = title.split("|")[0].strip() if "|" in title else title
    quote_kicker, quote_line = LUXURY_VIDEO_QUOTES.get(
        category,
        ("QUIET LUXURY EDIT", "Timeless silhouettes curated for effortless everyday elegance."),
    )

    f_micro = load_font(22, serif=False)
    f_kicker = load_font(24, serif=False)
    f_serif_lg = load_font(54, serif=True)
    f_serif_md = load_font(40, serif=True)
    f_body = load_font(28, serif=False)
    f_cta = load_font(24, serif=False)

    def make_stage(stage_num: int, out_jpg: str):
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)

        for y in range(0, 190):
            alpha = int(125 * (1 - y / 190))
            d.line([(0, y), (W, y)], fill=(18, 14, 11, alpha))

        if stage_num == 1:
            start_y = int(H * 0.80)
            for y in range(start_y, H):
                ratio = max(0.0, (y - start_y) / max(H - start_y, 1))
                alpha = int(175 * ratio)
                d.line([(0, y), (W, y)], fill=(18, 14, 11, alpha))
            d.text((W // 2, H - 155), f"CAPSULE LOOK {pid}", fill=(228, 198, 164, 255), font=f_kicker, anchor="mm")
            d.text((W // 2, H - 102), category, fill=(250, 247, 242, 255), font=f_serif_md, anchor="mm")

        elif stage_num == 2:
            start_y = int(H * 0.56)
            for y in range(start_y, H):
                ratio = max(0.0, (y - start_y) / max(H - start_y, 1))
                alpha = int(215 * (ratio ** 0.9))
                d.line([(0, y), (W, y)], fill=(18, 14, 11, alpha))

            card_box = [76, 1280, W - 76, 1740]
            d.rounded_rectangle(card_box, radius=28, fill=(24, 19, 16, 188), outline=(228, 198, 164, 165), width=2)
            d.text((W // 2, 1345), quote_kicker, fill=(228, 198, 164, 255), font=f_kicker, anchor="mm")
            d.line([(W // 2 - 60, 1378), (W // 2 + 60, 1378)], fill=(228, 198, 164, 170), width=2)

            wrapped_title = textwrap.wrap(short_title, width=22)[:2]
            yc = 1442
            for ln in wrapped_title:
                d.text((W // 2, yc), ln, fill=(250, 247, 242, 255), font=f_serif_lg, anchor="mm")
                yc += 64

            wrapped_q = textwrap.wrap(quote_line, width=36)[:2]
            yq = 1605
            for ln in wrapped_q:
                d.text((W // 2, yq), ln, fill=(228, 220, 212, 235), font=f_body, anchor="mm")
                yq += 40

        else:
            start_y = int(H * 0.54)
            for y in range(start_y, H):
                ratio = max(0.0, (y - start_y) / max(H - start_y, 1))
                alpha = int(230 * (ratio ** 0.85))
                d.line([(0, y), (W, y)], fill=(18, 14, 11, alpha))

            d.text((W // 2, 1340), f"{category.upper()}  •  LOOK {pid}", fill=(228, 198, 164, 255), font=f_kicker, anchor="mm")
            wrapped_title = textwrap.wrap(short_title, width=22)[:2]
            yc = 1418
            for ln in wrapped_title:
                d.text((W // 2, yc), ln, fill=(250, 247, 242, 255), font=f_serif_lg, anchor="mm")
                yc += 66

            d.text((W // 2, 1575), "Curated India & Global Links Available", fill=(225, 215, 205, 235), font=f_body, anchor="mm")
            d.rounded_rectangle([W // 2 - 260, 1642, W // 2 + 260, 1718], radius=38, fill=(250, 247, 242, 248))
            d.text((W // 2, 1680), f"TAP LINK TO SHOP LOOK {pid} →", fill=(24, 19, 16, 255), font=f_cta, anchor="mm")
            d.text((W // 2, 1775), "SAVE THIS PIN FOR STYLING INSPO", fill=(228, 198, 164, 220), font=f_micro, anchor="mm")

        # Draw luxury top brand & crisp outer hairline border on top
        d.text((W // 2, 74), "ARENA. STUDIOAURA", fill=(250, 247, 242, 240), font=f_micro, anchor="mm")
        d.line([(W // 2 - 90, 102), (W // 2 + 90, 102)], fill=(224, 193, 160, 180), width=2)
        d.rectangle([38, 38, W - 38, H - 38], outline=(250, 247, 242, 85), width=2)

        out_img = Image.alpha_composite(fitted.convert("RGBA"), ov).convert("RGB")
        out_img.save(out_jpg, "JPEG", quality=94)

    f1 = f"{out_mp4}_s1.jpg"
    f2 = f"{out_mp4}_s2.jpg"
    f3 = f"{out_mp4}_s3.jpg"
    make_stage(1, f1)
    make_stage(2, f2)
    make_stage(3, f3)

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

    # 1. Build 1 Fresh Image Pin per run (Rotating across 5 boards + 3 clean luxury templates)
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
        history["template_index"] = (tpl_idx + 1) % 3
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
            "local_file": rel_out,
            "source_photo": img_path,
        })
        print(f"Generated fresh IMAGE_PIN (tpl {tpl_idx % 3}): {rel_out} -> Board: {board}")

    # 2. Build/Send 1 Premium Video per DAY (Custom AI video first, else 1-Image Luxury Motion Poster)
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
