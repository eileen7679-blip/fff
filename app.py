"""生詞示意圖／影片生成器（Streamlit）

功能
1. 輸入生詞（可附拼音、英文、情境說明），自動產生示意圖提示詞。
2. 用免費或自備金鑰的圖像服務產生示意圖，可逐張重做、下載。
3. 產生「文字轉影片」工具用的影片提示詞。
4. 用示意圖自動合成教學影片（看圖猜詞 → 顯示詞語與拼音）。
"""
import base64
import glob
import io
import os
import tempfile
import zipfile
from urllib.parse import quote

import imageio
import numpy as np
import pandas as pd
import requests
import streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps

st.set_page_config(page_title="生詞示意圖／影片生成器", page_icon="🖼️", layout="wide")

COLS = ["詞語", "拼音", "英文", "情境說明", "自訂提示詞"]
SAMPLE = [
    ["菜單", "càidān", "menu", "餐廳裡，客人拿著一本菜單", ""],
    ["點菜", "diǎn cài", "order food", "客人對服務生指著菜單點菜", ""],
    ["服務生", "fúwùshēng", "waiter", "", ""],
    ["推薦", "tuījiàn", "recommend", "服務生向客人推薦一道菜", ""],
    ["帳單", "zhàngdān", "bill", "", ""],
    ["結帳", "jiézhàng", "pay the bill", "客人在櫃台付錢", ""],
]
STYLES = {
    "簡筆插畫（推薦）": "simple clean flat illustration, bold outlines, bright colors",
    "扁平向量圖": "flat vector illustration, minimal, solid colors",
    "兒童繪本": "cute children's picture book illustration, soft watercolor colors",
    "寫實照片": "realistic photograph, natural lighting",
    "黑白線稿": "black and white line drawing, simple outlines, coloring-book style",
}
AUDIENCE = {"成人": "adult learners", "大學生": "university students",
            "青少年": "teenage learners", "兒童": "young children"}

# ---------------------------------------------------------------- 狀態
ss = st.session_state
ss.setdefault("table_ver", 0)
ss.setdefault("table", pd.DataFrame([["", "", "", "", ""]], columns=COLS))
ss.setdefault("images", {})   # 詞語 -> PNG bytes
ss.setdefault("seeds", {})    # 詞語 -> int
ss.setdefault("video", None)


# ---------------------------------------------------------------- 工具函式
def meaning(row):
    return (row["英文"] or row["詞語"]).strip()


def image_prompt(row, style, audience, taiwan):
    custom = (row.get("自訂提示詞") or "").strip()
    if custom:
        return custom
    scene = (row.get("情境說明") or "").strip()
    scene_txt = f" Scene: {scene}." if scene else ""
    tw = " Set in an everyday Taiwan context where relevant." if taiwan else ""
    return (
        f"{STYLES[style]}. Show the meaning of the word \"{meaning(row)}\" "
        f"(Chinese: {row['詞語']}).{scene_txt}{tw} "
        f"One clear main subject, centered, plain light background, "
        f"no text, no letters, no captions, no watermark. "
        f"Suitable for {AUDIENCE[audience]} learning Chinese."
    )


def video_prompt(row, seconds, ratio, vstyle, audience):
    scene = (row.get("情境說明") or "").strip()
    scene_txt = f" Scene: {scene}." if scene else ""
    return (
        f"A {seconds}-second {vstyle} video clip, {ratio} aspect ratio, showing the meaning of "
        f"\"{meaning(row)}\".{scene_txt} One clear action or situation in a single continuous shot, "
        f"steady camera, simple uncluttered background, no on-screen text, no subtitles, no dialogue. "
        f"For {AUDIENCE[audience]} learning Chinese."
    )


def to_png(raw: bytes) -> bytes:
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def gen_pollinations(prompt, w, h, seed):
    url = f"https://image.pollinations.ai/prompt/{quote(prompt)}"
    r = requests.get(
        url,
        params={"width": w, "height": h, "seed": seed, "nologo": "true", "model": "flux"},
        timeout=120,
    )
    r.raise_for_status()
    if "image" not in r.headers.get("content-type", ""):
        raise RuntimeError("服務沒有回傳圖片，可能暫時無法使用。")
    return r.content


def gen_openai(prompt, size, key):
    from openai import OpenAI
    res = OpenAI(api_key=key).images.generate(model="gpt-image-1", prompt=prompt, size=size)
    return base64.b64decode(res.data[0].b64_json)


def make_image(prompt, provider, square, seed, key):
    if provider.startswith("免費"):
        w, h = (768, 768) if square else (1024, 576)
        return to_png(gen_pollinations(prompt, w, h, seed))
    if not key:
        raise RuntimeError("請先輸入 OpenAI 金鑰。")
    size = "1024x1024" if square else "1536x1024"
    return to_png(gen_openai(prompt, size, key))


def valid_rows(df):
    return [r for _, r in df.iterrows() if str(r["詞語"]).strip()]


def clean(df):
    return df.fillna("").astype(str)


# ---------------------------------------------------------------- 字型與影片
def find_font(uploaded):
    if uploaded is not None:
        p = os.path.join(tempfile.gettempdir(), "user_font" + os.path.splitext(uploaded.name)[1])
        with open(p, "wb") as f:
            f.write(uploaded.getvalue())
        return p
    patterns = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/**/NotoSansCJK*Regular*",
        "/usr/share/fonts/**/*CJK*",
        "/usr/share/fonts/**/*TC*",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msjh.ttc",
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat, recursive=True))
        if hits:
            return hits[0]
    return None


def load_font(path, size):
    name = os.path.basename(path)
    if "NotoSansCJK" in name and name.lower().endswith(".ttc"):
        try:
            return ImageFont.truetype(path, size, index=3)  # 繁體中文字形
        except (OSError, ValueError):
            pass
    return ImageFont.truetype(path, size)


def fit_font(draw, text, path, start, max_w):
    size = start
    while size > 24:
        f = load_font(path, size)
        box = draw.textbbox((0, 0), text, font=f)
        if box[2] - box[0] <= max_w:
            return f
        size -= 4
    return load_font(path, 24)


INK, SEAL, MUTED, BG = (29, 42, 68), (179, 52, 42), (85, 98, 122), (243, 246, 245)


def title_frame(title, sub, fp):
    c = Image.new("RGB", (1280, 720), BG)
    d = ImageDraw.Draw(c)
    d.text((640, 320), title, font=fit_font(d, title, fp, 110, 1100), fill=INK, anchor="mm")
    d.text((640, 440), sub, font=fit_font(d, sub, fp, 44, 1100), fill=MUTED, anchor="mm")
    return np.asarray(c)


def word_frame(img, row, reveal, fp):
    c = Image.new("RGB", (1280, 720), BG)
    d = ImageDraw.Draw(c)
    c.paste(ImageOps.fit(img, (600, 600)), (60, 60))
    d.rectangle([60, 60, 660, 660], outline=INK, width=3)
    cx = 970
    if reveal:
        d.text((cx, 270), row["詞語"], font=fit_font(d, row["詞語"], fp, 160, 520), fill=INK, anchor="mm")
        if str(row["拼音"]).strip():
            d.text((cx, 410), row["拼音"], font=fit_font(d, row["拼音"], fp, 62, 520), fill=SEAL, anchor="mm")
        if str(row["英文"]).strip():
            d.text((cx, 500), row["英文"], font=fit_font(d, row["英文"], fp, 46, 520), fill=MUTED, anchor="mm")
    else:
        d.text((cx, 360), "？", font=load_font(fp, 220), fill=SEAL, anchor="mm")
    return np.asarray(c)


def make_video(rows, images, title, seconds, guess, fp, fps=4):
    path = os.path.join(tempfile.gettempdir(), "vocab_video.mp4")
    writer = imageio.get_writer(path, fps=fps, codec="libx264", pixelformat="yuv420p", quality=7)
    try:
        t = title_frame(title or "生詞練習", "看圖猜詞" if guess else "認識生詞", fp)
        for _ in range(2 * fps):
            writer.append_data(t)
        for r in rows:
            img = Image.open(io.BytesIO(images[r["詞語"]])).convert("RGB")
            if guess:
                a = word_frame(img, r, False, fp)
                for _ in range(int(seconds / 2 * fps)):
                    writer.append_data(a)
                b = word_frame(img, r, True, fp)
                for _ in range(int(seconds / 2 * fps)):
                    writer.append_data(b)
            else:
                b = word_frame(img, r, True, fp)
                for _ in range(int(seconds * fps)):
                    writer.append_data(b)
    finally:
        writer.close()
    with open(path, "rb") as f:
        return f.read()


# ---------------------------------------------------------------- 側邊欄
with st.sidebar:
    st.header("設定")
    provider = st.radio("圖像來源", ["免費（Pollinations，不需金鑰）", "OpenAI（需自備金鑰）"])
    key = ""
    if provider.startswith("OpenAI"):
        try:
            key = st.secrets.get("OPENAI_API_KEY", "")
        except Exception:
            key = ""
        key = st.text_input("OpenAI 金鑰", value=key, type="password",
                            help="只存在這次瀏覽的記憶體中，不會被儲存。")
    style = st.selectbox("圖像風格", list(STYLES))
    audience = st.selectbox("學習者對象", list(AUDIENCE), index=1)
    square = st.radio("圖片比例", ["正方形（建議，可直接做影片）", "橫式"]).startswith("正方形")
    taiwan = st.checkbox("盡量符合臺灣生活情境", value=True)
    st.caption("圖片一律要求「不含文字」，詞語與拼音由影片或簡報另外加上，才不會出現 AI 生成的錯字。")

st.title("生詞示意圖／影片生成器")
st.write("輸入生詞，產生示意圖與教學影片。就算圖像服務暫時不能用，也能先拿到提示詞，貼到其他工具使用。")

tab1, tab2, tab3 = st.tabs(["1 輸入生詞", "2 示意圖", "3 影片"])

# ---------------------------------------------------------------- 分頁 1
with tab1:
    c1, c2 = st.columns([1, 5])
    if c1.button("載入範例"):
        ss.table = pd.DataFrame(SAMPLE, columns=COLS)
        ss.table_ver += 1
        ss.images, ss.seeds, ss.video = {}, {}, None
        st.rerun()
    c2.caption("「英文」會讓圖像更準確；抽象的詞（動詞、形容詞）請在「情境說明」寫一個畫面。「自訂提示詞」有填就優先使用。")
    edited = st.data_editor(
        ss.table, num_rows="dynamic", use_container_width=True,
        key=f"editor_{ss.table_ver}",
        column_config={c: st.column_config.TextColumn(c) for c in COLS},
    )
    df = clean(edited)
    rows = valid_rows(df)
    if rows:
        st.subheader("示意圖提示詞")
        for r in rows:
            st.markdown(f"**{r['詞語']}**")
            st.code(image_prompt(r, style, audience, taiwan), language=None, wrap_lines=True)
    else:
        st.info("請在上面的表格輸入至少一個詞語。")

# ---------------------------------------------------------------- 分頁 2
with tab2:
    if not rows:
        st.info("請先在「輸入生詞」填入詞語。")
    else:
        if st.button("產生全部示意圖", type="primary"):
            bar = st.progress(0.0)
            errors = []
            for i, r in enumerate(rows):
                w = r["詞語"]
                seed = ss.seeds.setdefault(w, 1)
                try:
                    ss.images[w] = make_image(image_prompt(r, style, audience, taiwan),
                                              provider, square, seed, key)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{w}：{e}")
                    break
                bar.progress((i + 1) / len(rows))
            bar.empty()
            if errors:
                st.error("產生失敗：" + errors[0] + "。可以改用側邊欄的另一種圖像來源，或複製提示詞到其他工具。")

        done = [r for r in rows if r["詞語"] in ss.images]
        if done:
            cols = st.columns(3)
            for i, r in enumerate(done):
                w = r["詞語"]
                with cols[i % 3]:
                    st.image(ss.images[w], caption=f"{w}　{r['拼音']}", use_container_width=True)
                    b1, b2 = st.columns(2)
                    if b1.button("重新生成", key=f"re_{i}_{w}"):
                        ss.seeds[w] = ss.seeds.get(w, 1) + 1
                        try:
                            ss.images[w] = make_image(image_prompt(r, style, audience, taiwan),
                                                      provider, square, ss.seeds[w], key)
                            ss.video = None
                        except Exception as e:  # noqa: BLE001
                            st.error(f"重新生成失敗：{e}")
                        st.rerun()
                    b2.download_button("下載", ss.images[w], file_name=f"{i+1:02d}_{w}.png",
                                       mime="image/png", key=f"dl_{i}_{w}")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for i, r in enumerate(done):
                    z.writestr(f"{i+1:02d}_{r['詞語']}.png", ss.images[r["詞語"]])
            st.download_button("下載全部圖片（ZIP）", buf.getvalue(), file_name="生詞示意圖.zip",
                               mime="application/zip")
        else:
            st.caption("按上方按鈕產生圖片。")

# ---------------------------------------------------------------- 分頁 3
with tab3:
    if not rows:
        st.info("請先在「輸入生詞」填入詞語。")
    else:
        st.subheader("A. 文字轉影片提示詞")
        st.caption("貼到 Sora、Veo、Runway、Kling、即夢等影片生成工具。每個詞一支短片。")
        v1, v2, v3 = st.columns(3)
        secs = v1.selectbox("秒數", [3, 5, 8], index=1)
        ratio = v2.selectbox("畫面比例", ["16:9", "9:16", "1:1"])
        vstyle = v3.selectbox("畫面風格", ["simple 2D animated", "realistic live-action"])
        for r in rows:
            st.markdown(f"**{r['詞語']}**")
            st.code(video_prompt(r, secs, ratio, vstyle, audience), language=None, wrap_lines=True)

        st.divider()
        st.subheader("B. 用示意圖自動合成教學影片")
        have = [r for r in rows if r["詞語"] in ss.images]
        if not have:
            st.info("請先到「示意圖」分頁產生圖片。")
        else:
            title = st.text_input("影片標題", value="生詞練習")
            s1, s2 = st.columns(2)
            per = s1.slider("每個詞的秒數", 3, 12, 6)
            guess = s2.checkbox("先看圖猜詞，後半段再顯示詞語", value=True)
            up = st.file_uploader("若影片的中文字變成方框，請上傳一個中文字型（.ttf、.otf）", type=["ttf", "otf"])
            fp = find_font(up)
            if fp is None:
                st.warning("找不到中文字型，請上傳字型檔，或在 packages.txt 加入 fonts-noto-cjk。")
            elif st.button("合成影片", type="primary"):
                with st.spinner("正在合成影片……"):
                    try:
                        ss.video = make_video(have, ss.images, title, per, guess, fp)
                    except Exception as e:  # noqa: BLE001
                        st.error(f"合成失敗：{e}")
            if ss.video:
                st.video(ss.video)
                st.download_button("下載影片（MP4）", ss.video, file_name="生詞教學影片.mp4", mime="video/mp4")
