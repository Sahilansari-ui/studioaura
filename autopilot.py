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

DAILY_IMAGE_PINS = 2
DAILY_VIDEO_PINS = 1
HISTORY_FILE = "posted_history.json"
SITE_BASE_URL = "https://sahilansari-ui.github.io/studioaura/"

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
                return data
        except Exception:
            pass
    return {"posted_images": [], "posted_videos": []}


def save_history(history: dict):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


def load_font(size: int, serif: bool = False):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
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


def infer_category_from_filename(rel_path: str):
    fname = os.path.basename(rel_path).lower()
    for prefix, (cat, board) in PREFIX_TO_CATEGORY.items():
        if fname.startswith(prefix):
            return cat, board
    return "Quiet Luxury Office", "Quiet Luxury Office Outfits"


def render_framed_card(image_path: str, width: int, height: int, category: str, title: str, cta_text: str, out_path: str):
    base = Image.open(image_path).convert("RGB")
    canvas = ImageOps.fit(base, (width, height), method=Image.Resampling.LANCZOS)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    for y in range(0, int(height * 0.14)):
        alpha = int(130 * (1 - y / max(int(height * 0.14), 1)))
        odraw.line([(0, y), (width, y)], fill=(18, 15, 13, alpha))

    odraw.rounded_rectangle([width // 2 - 210, 44, width // 2 + 210, 98], radius=27, fill=(24, 20, 17, 175))
    f_top = load_font(22, serif=False)
    odraw.text((width // 2, 71), "ARENA. STUDIOAURA", fill=(250, 247, 242, 255), font=f_top, anchor="mm")

    panel_top = int(height * 0.66)
    for y in range(panel_top, height):
        alpha = int(232 * ((y - panel_top) / max(height - panel_top, 1)) ** 0.85)
        odraw.line([(0, y), (width, y)], fill=(20, 16, 13, alpha))

    f_cat = load_font(24, serif=False)
    f_title = load_font(46, serif=True)
    f_cta = load_font(22, serif=False)

    short_title = title.split("|")[0].strip() if "|" in title else title
    wrapped = textwrap.wrap(short_title, width=25)[:3]

    odraw.text((width // 2, int(height * 0.75)), category.upper(), fill=(224, 193, 160, 255), font=f_cat, anchor="mm")
    y_cursor = int(height * 0.805)
    for line in wrapped:
        odraw.text((width // 2, y_cursor), line, fill=(250, 247, 242, 255), font=f_title, anchor="mm")
        y_cursor += 56

    odraw.rounded_rectangle([width // 2 - 195, height - 104, width // 2 + 195, height - 48], radius=28, fill=(250, 247, 242, 242))
    odraw.text((width // 2, height - 76), cta_text, fill=(24, 20, 17, 255), font=f_cta, anchor="mm")

    final_img = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    final_img.save(out_path, "JPEG", quality=92)


def render_video_pin(primary_img: str, secondary_img: str, category: str, title: str, out_mp4: str):
    os.makedirs(os.path.dirname(out_mp4), exist_ok=True)
    frame1 = out_mp4 + "_f1.jpg"
    frame2 = out_mp4 + "_f2.jpg"
    render_framed_card(primary_img, 1080, 1920, category, title, "TAP LINK TO SHOP", frame1)
    render_framed_card(secondary_img or primary_img, 1080, 1920, category, "Curated Quiet Luxury Edit", "ARENA. STUDIOAURA", frame2)

    cmd = [
        "ffmpeg", "-y",
        "-i", frame1,
        "-i", frame2,
        "-filter_complex",
        (
            "[0:v]scale=1240:-1,zoompan=z='min(zoom+0.0014,1.14)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=105:s=1080x1920:fps=30,fps=30,settb=1/30,setpts=PTS-STARTPTS,format=yuv420p[v0];"
            "[1:v]scale=1240:-1,zoompan=z='if(lte(on,1),1.14,max(1.0,zoom-0.0014))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=105:s=1080x1920:fps=30,fps=30,settb=1/30,setpts=PTS-STARTPTS,format=yuv420p[v1];"
            "[v0][v1]xfade=transition=smoothleft:duration=0.6:offset=2.9,format=yuv420p[v]"
        ),
        "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-movflags", "+faststart",
        out_mp4,
    ]
    subprocess.run(cmd, check=True)
    for tmp in (frame1, frame2):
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

    fresh_for_image = [p for p in all_images if p not in posted_imgs]
    fresh_for_video = [p for p in all_images if p not in posted_vids]

    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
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

    selected_img_paths = fresh_for_image[:DAILY_IMAGE_PINS]
    for idx, img_path in enumerate(selected_img_paths, start=1):
        pid, cat, board, title, desc, dest_url = match_metadata(img_path)
        qid = f"{today_ist}-IMG-{idx:02d}"
        rel_out = f"generated/{today_ist}/{qid}.jpg"
        render_framed_card(img_path, 1000, 1500, cat, title, "SHOP THE LOOKBOOK", rel_out)
        history["posted_images"].append(img_path)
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
        print(f"Generated fresh IMAGE_PIN: {rel_out} from {img_path}")

    selected_vid_paths = fresh_for_video[:DAILY_VIDEO_PINS]
    for idx, img_path in enumerate(selected_vid_paths, start=1):
        pid, cat, board, title, desc, dest_url = match_metadata(img_path)
        prefix = os.path.basename(img_path).lower().split("_")[0]
        same_cat = [p for p in all_images if os.path.basename(p).lower().startswith(prefix) and p != img_path]
        second_img = same_cat[0] if same_cat else img_path

        qid = f"{today_ist}-VID-{idx:02d}"
        rel_out = f"generated/{today_ist}/{qid}.mp4"
        render_video_pin(img_path, second_img, cat, title, rel_out)
        history["posted_videos"].append(img_path)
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
            "source_photo": img_path,
        })
        print(f"Generated fresh VIDEO_PIN: {rel_out} from {img_path} + {second_img}")

    if not manifest:
        print("ALL PHOTOS USED! Sunday fresh drop upload karo assets/arena/ mein taaki naye fresh pins aur videos ban sakein.")

    save_history(history)
    with open("generated/today_pins.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"Saved generated/today_pins.json ({len(manifest)} items). Remaining fresh images: {len(fresh_for_image) - len(selected_img_paths)}")


def dispatch_mode():
    if not os.path.exists("generated/today_pins.json"):
        print("No generated/today_pins.json found.")
        return

    with open("generated/today_pins.json", "r", encoding="utf-8") as f:
        pins = json.load(f)

    if not pins:
        print("No new pins to dispatch today. Upload fresh photos to assets/arena/.")
        return

    time.sleep(8)
    for pin in pins:
        if pin["pin_type"] == "IMAGE_PIN":
            if MAKE_WEBHOOK_URL:
                resp = requests.post(MAKE_WEBHOOK_URL, json=pin, timeout=30)
                print(f"Sent IMAGE_PIN {pin['queue_id']} to Make.com -> HTTP {resp.status_code}")
                time.sleep(2)
            else:
                print(f"MAKE_WEBHOOK_URL not set. Skipping Make.com for {pin['queue_id']}.")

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
