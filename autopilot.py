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


def resolve_local_image(rel_path: str):
    rel_path = str(rel_path).strip().lstrip("/")
    if rel_path and os.path.exists(rel_path):
        return rel_path
    for p in sorted(glob.glob("assets/arena/*.*")):
        if p.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            return p
    return None


def make_editorial_base(width: int, height: int, category: str, product_id: str) -> Image.Image:
    img = Image.new("RGB", (width, height), (242, 235, 225))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        ratio = y / max(height - 1, 1)
        r = int(246 - 24 * ratio)
        g = int(239 - 32 * ratio)
        b = int(230 - 38 * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    draw.rectangle([48, 48, width - 48, height - 48], outline=(139, 94, 60), width=3)
    f_eyebrow = load_font(28, serif=False)
    f_brand = load_font(62, serif=True)
    draw.text((width // 2, int(height * 0.28)), category.upper(), fill=(139, 94, 60), font=f_eyebrow, anchor="mm")
    draw.text((width // 2, int(height * 0.36)), "ARENA. STUDIOAURA", fill=(28, 23, 20), font=f_brand, anchor="mm")
    draw.text((width // 2, int(height * 0.43)), f"CURATED LOOK {product_id}", fill=(107, 94, 85), font=f_eyebrow, anchor="mm")
    return img


def render_framed_card(image_path, width: int, height: int, category: str, title: str, product_id: str, out_path: str):
    if image_path and os.path.exists(image_path):
        base = Image.open(image_path).convert("RGB")
        canvas = ImageOps.fit(base, (width, height), method=Image.Resampling.LANCZOS)
    else:
        canvas = make_editorial_base(width, height, category, product_id)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)

    # Top brand badge
    odraw.rounded_rectangle([width // 2 - 220, 44, width // 2 + 220, 102], radius=28, fill=(28, 23, 20, 185))
    f_top = load_font(24, serif=False)
    odraw.text((width // 2, 73), "ARENA. STUDIOAURA", fill=(250, 247, 242, 255), font=f_top, anchor="mm")

    # Bottom gradient panel
    panel_top = int(height * 0.68)
    for y in range(panel_top, height):
        alpha = int(225 * ((y - panel_top) / max(height - panel_top, 1)) ** 0.85)
        odraw.line([(0, y), (width, y)], fill=(22, 18, 15, alpha))

    f_cat = load_font(26, serif=False)
    f_title = load_font(48, serif=True)
    f_cta = load_font(24, serif=False)

    short_title = title.split("|")[0].strip() if "|" in title else title
    wrapped = textwrap.wrap(short_title, width=26)[:3]

    odraw.text((width // 2, int(height * 0.76)), category.upper(), fill=(224, 193, 160, 255), font=f_cat, anchor="mm")
    y_cursor = int(height * 0.815)
    for line in wrapped:
        odraw.text((width // 2, y_cursor), line, fill=(250, 247, 242, 255), font=f_title, anchor="mm")
        y_cursor += 58

    odraw.rounded_rectangle([width // 2 - 190, height - 108, width // 2 + 190, height - 48], radius=30, fill=(250, 247, 242, 240))
    odraw.text((width // 2, height - 78), "SHOP THE LOOKBOOK", fill=(28, 23, 20, 255), font=f_cta, anchor="mm")

    final_img = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    final_img.save(out_path, "JPEG", quality=92)


def render_video_pin(primary_img, secondary_img, category: str, title: str, product_id: str, out_mp4: str):
    os.makedirs(os.path.dirname(out_mp4), exist_ok=True)
    frame1 = out_mp4 + "_f1.jpg"
    frame2 = out_mp4 + "_f2.jpg"
    render_framed_card(primary_img, 1080, 1920, category, title, product_id, frame1)
    render_framed_card(secondary_img or primary_img, 1080, 1920, category, title, product_id, frame2)

    cmd = [
        "ffmpeg", "-y",
        "-i", frame1,
        "-i", frame2,
        "-filter_complex",
        (
            "[0:v]scale=1200:-1,zoompan=z='min(zoom+0.0012,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=105:s=1080x1920:fps=30,fps=30,settb=1/30,setpts=PTS-STARTPTS,format=yuv420p[v0];"
            "[1:v]scale=1200:-1,zoompan=z='min(zoom+0.0012,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=105:s=1080x1920:fps=30,fps=30,settb=1/30,setpts=PTS-STARTPTS,format=yuv420p[v1];"
            "[v0][v1]xfade=transition=fade:duration=0.6:offset=2.9,format=yuv420p[v]"
        ),
        "-map", "[v]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-movflags", "+faststart",
        out_mp4,
    ]
    subprocess.run(cmd, check=True)
    for tmp in (frame1, frame2):
        if os.path.exists(tmp):
            os.remove(tmp)


def build_mode():
    sheet_id = extract_sheet_id(SHEET_URL)
    print("Syncing Google Sheet...")
    vault_df = load_sheet_tab(sheet_id, "Product_Vault")
    queue_df = load_sheet_tab(sheet_id, "4Month_Autopilot_Queue")

    # 1. Sync products.json for live website
    products = []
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

    with open("products.json", "w", encoding="utf-8") as f:
        json.dump(products, f, indent=2, ensure_ascii=False)
    print(f"Saved products.json ({len(products)} products).")

    # 2. Generate today's 5 pins (IST)
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    queue_df["Post_Date"] = queue_df["Post_Date"].astype(str).str.strip()
    queue_df["Status"] = queue_df["Status"].astype(str).str.strip().str.upper()

    todays = queue_df[(queue_df["Post_Date"] == today_ist) & (queue_df["Status"] != "POSTED")]
    if todays.empty:
        print(f"No pins matched {today_ist}; picking next 5 PENDING pins.")
        todays = queue_df[queue_df["Status"] != "POSTED"].head(5)

    out_dir = os.path.join("generated", today_ist)
    os.makedirs(out_dir, exist_ok=True)
    manifest = []

    for _, row in todays.iterrows():
        qid = str(row.get("Queue_ID", "PIN")).strip()
        pin_type = str(row.get("Pin_Type", "IMAGE_PIN")).strip().upper()
        pid = str(row.get("Product_ID", "")).strip()
        category = str(row.get("Category", "Quiet Luxury")).strip()
        title = str(row.get("Pin_Title_SEO", row.get("Product_Name", ""))).strip()
        desc = str(row.get("Pin_Description_Hashtags", "")).strip()
        board = str(row.get("Pinterest_Board", "Quiet Luxury")).strip()
        dest_url = str(row.get("Destination_URL", "https://sahilansari-ui.github.io/studioaura/")).strip()
        post_time = str(row.get("Post_Time_IST", "")).strip()

        p_img = resolve_local_image(row.get("Arena_Primary_Photo", ""))
        s_img = resolve_local_image(row.get("Arena_Secondary_Photo", ""))

        if pin_type == "VIDEO_PIN":
            rel_out = f"generated/{today_ist}/{qid}.mp4"
            render_video_pin(p_img, s_img, category, title, pid, rel_out)
        else:
            rel_out = f"generated/{today_ist}/{qid}.jpg"
            render_framed_card(p_img, 1000, 1500, category, title, pid, rel_out)

        media_url = (REPO_RAW_BASE + rel_out) if REPO_RAW_BASE else rel_out
        manifest.append({
            "queue_id": qid,
            "post_date": today_ist,
            "post_time_ist": post_time,
            "pin_type": pin_type,
            "product_id": pid,
            "category": category,
            "title": title,
            "description": desc,
            "board": board,
            "destination_url": dest_url,
            "media_url": media_url,
        })
        print(f"Generated {pin_type}: {rel_out}")

    with open("generated/today_pins.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(f"Saved generated/today_pins.json ({len(manifest)} pins).")


def dispatch_mode():
    if not MAKE_WEBHOOK_URL:
        print("MAKE_WEBHOOK_URL abhi set nahi hai. Pins generated/today_pins.json mein ready hain.")
        return
    if not os.path.exists("generated/today_pins.json"):
        print("No generated/today_pins.json found.")
        return
    time.sleep(10)
    with open("generated/today_pins.json", "r", encoding="utf-8") as f:
        pins = json.load(f)
    for pin in pins:
        resp = requests.post(MAKE_WEBHOOK_URL, json=pin, timeout=30)
        print(f"Sent {pin['queue_id']} to Make.com -> HTTP {resp.status_code}")
        time.sleep(2)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--build"
    if mode == "--dispatch":
        dispatch_mode()
    else:
        build_mode()
