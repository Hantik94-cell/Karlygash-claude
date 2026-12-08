"""Референс-2 стиліндегі монтаж (Telegram-стиль сары карточкалар, декоративті субтитрлер,
қара мыжылған қағаз фондағы акцент кадр, жарық жыпылықтауы, соңында телефон макеті).

Қолданылуы:
    python3 render.py <оригинал.mp4> <whisper.json> <шығыс.mp4> [--preview SEC [SEC ...]]
"""
import json, math, os, random, re, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from script import LINES, CARDS, PAPER, FLASHES, PHONE, ZOOM_OFF

W, H, FPS = 1080, 1920, 30
SRC_W, SRC_H = 1296, 2304          # 1.2x қор — punch-in зум үшін
FD = os.path.join(HERE, "fonts")
ALT = lambda w, s: ImageFont.truetype(f"{FD}/MontserratAlternates_{w}.ttf", s)
YES = lambda s: ImageFont.truetype(f"{FD}/YesevaOne_400Regular.ttf", s)
LOB = lambda s: ImageFont.truetype(f"{FD}/Lobster_400Regular.ttf", s)

WHITE = (255, 255, 255, 255)
YELLOW = (255, 214, 48, 255)
MAGENTA = (214, 28, 170, 255)
RED = (226, 30, 38, 255)
CARD_Y = (255, 222, 0, 255)
OUTL = (34, 18, 10, 255)

CAP_Y = 1600      # негізгі субтитр (кеуде тұсы)
TOP_Y = 330       # карточкалар / үлкен сөздер (жоғарғы бөлік)


# ------------------------------------------------------------------ мәтін
def text_im(text, font, fill=WHITE, stroke=0, stroke_fill=(0, 0, 0, 255)):
    bb = font.getbbox(text, stroke_width=stroke)
    asc, desc = font.getmetrics()
    im = Image.new("RGBA", (bb[2] - bb[0] + 8 + stroke * 2, asc + desc + stroke * 2 + 8))
    ImageDraw.Draw(im).text((-bb[0] + 4 + stroke, 4 + stroke), text, font=font, fill=fill,
                            stroke_width=stroke, stroke_fill=stroke_fill)
    return im


def shadow(im, r=7, a=150, off=(0, 5), pad=24):
    out = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2))
    m = Image.new("L", out.size)
    m.paste(im.getchannel("A").point(lambda v: v * a // 255), (pad + off[0], pad + off[1]))
    out.paste((0, 0, 0, 255), (0, 0), m.filter(ImageFilter.GaussianBlur(r)))
    out.alpha_composite(im, (pad, pad))
    return out


def hcat(ims, gap, valign="base"):
    w = sum(i.width for i in ims) + gap * (len(ims) - 1)
    h = max(i.height for i in ims)
    out, x = Image.new("RGBA", (w, h)), 0
    for i in ims:
        out.alpha_composite(i, (x, h - i.height if valign == "base" else (h - i.height) // 2))
        x += i.width + gap
    return out


def vcat(ims, gap=-10, offsets=None):
    offsets = offsets or [0] * len(ims)
    w = max(i.width + abs(o) for i, o in zip(ims, offsets))
    h = sum(i.height for i in ims) + gap * (len(ims) - 1)
    out, y = Image.new("RGBA", (w + 4, h)), 0
    for i, o in zip(ims, offsets):
        out.alpha_composite(i, ((w - i.width) // 2 + o, y))
        y += i.height + gap
    return out


def line_im(s, size):
    """'ақ мәтін *сары сөз*' -> бір жол сурет."""
    parts = [p for p in re.split(r"(\*[^*]+\*)", s) if p.strip()]
    ims = []
    for p in parts:
        if p.startswith("*"):
            ims.append(text_im(p.strip("*").strip(), YES(int(size * 1.08)), YELLOW, stroke=4, stroke_fill=OUTL))
        else:
            ims.append(text_im(p.strip(), ALT("700Bold", size), stroke=4, stroke_fill=OUTL))
    return hcat(ims, int(size * 0.22))


def make_caption(chunk):
    """Субтитр бөлігі. Префикстер: '#' — үлкен сөз, '~' — Lobster стикер, '/' — екі жол."""
    kind = "big" if chunk.startswith("#") else "norm"
    chunk = chunk.lstrip("#")
    sticker = None
    if "~" in chunk:
        chunk, sticker = [s.strip() for s in chunk.split("~", 1)]
    lines = [l.strip() for l in chunk.split("/") if l.strip()]
    size = 128 if kind == "big" else 74
    while True:
        if kind == "big":
            ims = [text_im(l.strip("*"), ALT("900Black", size), YELLOW if l.startswith("*") else WHITE,
                           stroke=6, stroke_fill=OUTL) for l in lines]
        else:
            ims = [line_im(l, size) for l in lines]
        if max(i.width for i in ims) <= 980 or size < 44:
            break
        size -= 4
    offs = [0] + [70 * (k % 2 and 1 or -1) for k in range(1, len(ims))] if len(ims) > 1 else [0]
    block = vcat(ims, gap=-14, offsets=offs)
    if sticker:
        st = text_im(sticker, LOB(84), YELLOW, stroke=4, stroke_fill=(40, 20, 0, 255))
        st = st.rotate(7, expand=True, resample=Image.BICUBIC)
        out = Image.new("RGBA", (max(block.width, st.width + 220), block.height + st.height - 40))
        out.alpha_composite(block, ((out.width - block.width) // 2, 0))
        out.alpha_composite(st, (out.width - st.width - 10, block.height - 48))
        block = out
    return shadow(block, r=10, a=210, off=(0, 6)), kind


# ------------------------------------------------------------------ карточкалар
def rounded(w, h, r, fill):
    im = Image.new("RGBA", (w, h))
    ImageDraw.Draw(im).rounded_rectangle([0, 0, w - 1, h - 1], r, fill=fill)
    return im


def make_card(c):
    """Telegram-посттағы сары карточка: үлкен күлгін сөз + кішкене жазу."""
    big = text_im(c["big"], ALT("900Black", c.get("size", 104)), MAGENTA)
    while big.width > 760:
        c["size"] = c.get("size", 104) - 6
        big = text_im(c["big"], ALT("900Black", c["size"]), MAGENTA)
    sub = text_im(c.get("sub", ""), ALT("700Bold", 38), (40, 30, 30, 255)) if c.get("sub") else None
    w = max(big.width, sub.width if sub else 0) + 110
    h = big.height + (sub.height if sub else 0) + 70
    card = rounded(w, h, 26, CARD_Y)
    card.alpha_composite(big, ((w - big.width) // 2, 30))
    if sub:
        card.alpha_composite(sub, ((w - sub.width) // 2, 30 + big.height - 6))
    # Telegram стиліндегі ақ «пост» жиегі
    frame = rounded(w + 24, h + 24 + 54, 30, (255, 255, 255, 255))
    d = ImageDraw.Draw(frame)
    d.ellipse([22, h + 24 + 10, 58, h + 24 + 46], fill=(170, 110, 230, 255))
    d.text((72, h + 24 + 12), c.get("meta", "Сенімді баспана"), font=ALT("700Bold", 28), fill=(64, 130, 210, 255))
    frame.alpha_composite(card, (12, 12))
    frame = frame.rotate(c.get("tilt", 0), expand=True, resample=Image.BICUBIC)
    return shadow(frame, r=16, a=120, off=(0, 10), pad=40)


# ------------------------------------------------------------------ мыжылған қағаз
def crumpled_paper(w, h, seed=7, base=(38, 37, 36)):
    rng = np.random.default_rng(seed)
    sw, sh = w // 2, h // 2
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    hgt = np.zeros((sh, sw), np.float32)
    for _ in range(70):  # кездейсоқ бүктелу сызықтары -> қырлы беткей
        ang = rng.uniform(0, math.pi)
        nx, ny = math.cos(ang), math.sin(ang)
        c = rng.uniform(-0.2, 1.2) * (abs(nx) * sw + abs(ny) * sh)
        hgt += rng.uniform(0.3, 1.0) * np.abs(nx * xx + ny * yy - c) * rng.choice([-1, 1]) / 60
    gy, gx = np.gradient(hgt)
    light = np.clip(0.5 + (gx * -0.6 + gy * -0.8) * 1.8, 0, 1)
    noise = rng.normal(0, 1, (sh, sw)).astype(np.float32)
    shade = (light - 0.5) * 34 + noise * 3
    arr = np.stack([np.clip(b + shade, 0, 255) for b in base], -1).astype(np.uint8)
    im = Image.fromarray(arr, "RGB").resize((w, h), Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.6))
    vig = Image.radial_gradient("L").resize((w, h)).point(lambda v: int(v * 0.55))
    return Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), im, vig).convert("RGBA")


def sticker_frame(frame_rgb, w, tilt):
    """Кадрды ақ жиекті стикерге айналдыру."""
    h = int(w * frame_rgb.height / frame_rgb.width)
    ph = frame_rgb.resize((w, h), Image.BILINEAR).convert("RGBA")
    m = Image.new("L", (w, h))
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], 28, fill=255)
    ph.putalpha(m)
    b = 12
    out = rounded(w + b * 2, h + b * 2, 34, (255, 255, 255, 255))
    out.alpha_composite(ph, (b, b))
    return shadow(out.rotate(tilt, expand=True, resample=Image.BICUBIC), r=18, a=170, off=(0, 14), pad=40)


def phone_frame(screen, sw=560):
    sh = int(sw * 2.1)
    scr = screen.resize((sw, sh), Image.BILINEAR).convert("RGBA")
    m = Image.new("L", (sw, sh))
    ImageDraw.Draw(m).rounded_rectangle([0, 0, sw - 1, sh - 1], 56, fill=255)
    scr.putalpha(m)
    b = 22
    body = Image.new("RGBA", (sw + b * 2, sh + b * 2))
    d = ImageDraw.Draw(body)
    d.rounded_rectangle([0, 0, body.width - 1, body.height - 1], 76, fill=(28, 70, 40, 255))
    d.rounded_rectangle([5, 5, body.width - 6, body.height - 6], 72, fill=(12, 14, 12, 255))
    body.alpha_composite(scr, (b, b))
    d = ImageDraw.Draw(body)
    d.rounded_rectangle([body.width // 2 - 80, b + 16, body.width // 2 + 80, b + 58], 22, fill=(0, 0, 0, 255))
    return shadow(body, r=26, a=190, off=(0, 20), pad=60)


# ------------------------------------------------------------------ уақыт
def norm(s):
    return re.sub(r"[^\w]", "", s.lower())


def chunk_times(seg, line):
    words = seg["words"]
    lens = [max(1, len(norm(w["w"]))) for w in words]
    tot = sum(lens)
    pts, acc = [(0.0, words[0]["s"])], 0
    for w, l in zip(words, lens):
        pts.append(((acc + l * 0.1) / tot, w["s"]))
        acc += l
        pts.append((acc / tot, w["e"]))

    def t_at(f):
        for (f0, t0), (f1, t1) in zip(pts, pts[1:]):
            if f <= f1:
                return t0 if f1 == f0 else t0 + (t1 - t0) * (f - f0) / (f1 - f0)
        return pts[-1][1]

    chunks = [c.strip() for c in line.split("|")]
    clean = lambda c: norm(re.sub(r"~.*", "", c).replace("*", "").replace("#", ""))
    clens = [max(1, len(clean(c))) for c in chunks]
    ctot, acc, out = sum(clens), 0, []
    for c, l in zip(chunks, clens):
        out.append([c, t_at(acc / ctot)])
        acc += l
    for i, c in enumerate(out):
        c.append(out[i + 1][1] if i + 1 < len(out) else seg["end"] + 0.15)
    out[0][1] = min(out[0][1], seg["start"] + 0.03)
    return out


def ease_out(x):
    return 1 - (1 - x) ** 3


def ease_back(x, s=1.7):
    x -= 1
    return 1 + (s + 1) * x ** 3 + s * x ** 2


def put(frame, im, cx, cy, sc=1.0, alpha=1.0, rot=0):
    if alpha <= 0.01:
        return
    if rot:
        im = im.rotate(rot, expand=True, resample=Image.BILINEAR)
    if abs(sc - 1) > 0.004:
        im = im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.BILINEAR)
    if alpha < 0.995:
        im = im.copy()
        im.putalpha(im.getchannel("A").point(lambda a: int(a * alpha)))
    frame.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))


# ------------------------------------------------------------------ негізгі
def main():
    src, raw, dst = sys.argv[1:4]
    previews = [float(x) for x in sys.argv[sys.argv.index("--preview") + 1:]] if "--preview" in sys.argv else None
    segs = json.load(open(raw))
    assert len(segs) == len(LINES), (len(segs), len(LINES))

    caps = []
    for seg, line in zip(segs, LINES):
        for text, t0, t1 in chunk_times(seg, line):
            im, kind = make_caption(text)
            caps.append([t0, t1, im, kind])
    for i in range(len(caps) - 1):
        caps[i][1] = min(caps[i][1], caps[i + 1][0])
    cards = [(c["t0"], c["t1"], make_card(dict(c))) for c in CARDS]
    paper = crumpled_paper(W, H)
    paper_txt = {}
    for p in PAPER:
        el = []
        for e in p["items"]:
            if e["kind"] == "red":
                im = shadow(text_im(e["text"], ALT("900Black", e.get("size", 150)), RED), r=10, a=160)
            elif e["kind"] == "yellow":
                im = shadow(text_im(e["text"], ALT("900Black", e.get("size", 64)), YELLOW,
                                    stroke=2, stroke_fill=(30, 20, 0, 255)), r=8, a=150)
            else:
                im = shadow(text_im(e["text"], ALT("800ExtraBold", e.get("size", 56))), r=8, a=150)
            el.append((e, im))
        paper_txt[id(p)] = el
    zooms = []  # (t0, t1, z) — сегмент сайын кезектесетін punch-in
    for i, s in enumerate(segs):
        z = 1.0 if i % 2 == 0 else 1.17
        if any(a <= s["start"] < b for a, b in ZOOM_OFF):
            z = 1.0
        zooms.append((s["start"] - (0.15 if i else 0), z))

    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "csv=p=0", src]))
    times = previews if previews is not None else [i / FPS for i in range(int(dur * FPS))]

    grade = (f"scale={SRC_W}:{SRC_H}:flags=lanczos,fps={FPS},"
             "eq=contrast=1.08:saturation=1.12:gamma=0.97,"
             "colorbalance=rs=0.03:bs=-0.04:rm=0.02:bm=-0.03")

    def reader(t0):
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{t0:.3f}", "-i", src, "-vf", grade,
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        return subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=SRC_W * SRC_H * 3 * 2)

    if previews is None:
        enc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
             "-r", str(FPS), "-i", "-", "-i", src, "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
             "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-shortest", "-movflags", "+faststart", dst],
            stdin=subprocess.PIPE)
        rd = reader(0)

    fsz = SRC_W * SRC_H * 3
    for idx, t in enumerate(times):
        if previews is None:
            buf = rd.stdout.read(fsz)
            if len(buf) < fsz:
                break
        else:
            rd = reader(t)
            buf = rd.stdout.read(fsz)
            rd.kill()
        src_im = Image.frombuffer("RGB", (SRC_W, SRC_H), buf)

        # --- punch-in зум (бет ортасына қарай)
        z = 1.0
        for zt, zz in zooms:
            if t >= zt:
                z = zz
        cw, ch = SRC_W / (1.2 / 1.0) * (1.2 / z) * (1080 / 1080), SRC_H * (1 / z)
        cw = SRC_W / z
        ch = SRC_H / z
        cx, cy = SRC_W * 0.5, SRC_H * 0.40
        x0 = min(max(0, cx - cw / 2), SRC_W - cw)
        y0 = min(max(0, cy - ch / 2), SRC_H - ch)
        base = src_im.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))
        fr = base.convert("RGBA")

        # --- қағаз фондағы акцент кадр
        in_paper = None
        for p in PAPER:
            if p["t0"] <= t < p["t1"]:
                in_paper = p
        if in_paper:
            p = in_paper
            fr = paper.copy()
            lt = t - p["t0"]
            st = sticker_frame(base, 430, -6)
            k = ease_back(min(1, lt / 0.3))
            put(fr, st, W / 2 + 150, 1450 + (1 - k) * 500, 1.0, min(1, lt / 0.15))
            for e, im in paper_txt[id(p)]:
                if t < p["t0"] + e["at"]:
                    continue
                et = t - p["t0"] - e["at"]
                put(fr, im, W / 2, e["y"], 1.25 - 0.25 * ease_out(min(1, et / 0.14)), min(1, et / 0.08))
                if e.get("strike_at") is not None and lt > e["strike_at"]:
                    s = ease_out(min(1, (lt - e["strike_at"]) / 0.22))
                    d = ImageDraw.Draw(fr)
                    x1, x2 = W / 2 - im.width / 2 + 30, W / 2 + im.width / 2 - 30
                    yA, yB = e["y"] + 40, e["y"] - 40
                    d.line([(x1, yA), (x1 + (x2 - x1) * s, yA + (yB - yA) * s)], fill=RED, width=16)

        # --- соңғы телефон макеті
        if PHONE and t >= PHONE["t0"]:
            lt = t - PHONE["t0"]
            k = ease_back(min(1, lt / 0.4))
            bg = paper.copy()
            ph = phone_frame(base)
            put(bg, ph, W / 2, 1000 + (1 - k) * 900, 0.98 + 0.02 * k)
            for e in PHONE["items"]:
                if lt >= e["at"]:
                    et = lt - e["at"]
                    im = shadow(text_im(e["text"], ALT("900Black", e["size"]),
                                        YELLOW if e.get("yellow") else WHITE), r=8, a=170)
                    put(bg, im, W / 2, e["y"], 1.2 - 0.2 * ease_out(min(1, et / 0.15)), min(1, et / 0.1))
            fr = bg

        # --- сары карточкалар (жоғарыдан шығып, ауысқанда жоғары сырғиды)
        if not in_paper:
            for t0, t1, im in cards:
                if t0 <= t < t1:
                    a = ease_out(min(1, (t - t0) / 0.22))
                    y = TOP_Y + (1 - a) * 160
                    alpha = min(1, (t - t0) / 0.12)
                    if t > t1 - 0.15:
                        k = (t1 - t) / 0.15
                        y -= (1 - k) * 180
                        alpha *= k
                    put(fr, im, W / 2, y, 1.0, alpha)

        # --- субтитр
        if not (PHONE and t >= PHONE["t0"]):
            for t0, t1, im, kind in caps:
                if t0 <= t < t1:
                    a = min(1, (t - t0) / 0.13)
                    if kind == "big":
                        y = TOP_Y if not in_paper else 300
                        put(fr, im, W / 2, y, 1.35 - 0.35 * ease_out(a), a)
                    else:
                        y = CAP_Y if not in_paper else 980
                        put(fr, im, W / 2, y, 1.12 - 0.12 * ease_out(a), a)

        # --- жарық жыпылықтауы (light leak)
        for ft in FLASHES:
            if ft - 0.05 <= t < ft + 0.4:
                k = 1 - abs((t - ft - 0.08) / 0.32)
                k = max(0, min(1, k)) ** 1.2
                leak = Image.radial_gradient("L").resize((W * 2, H * 2)).crop((W // 2, H // 3, W // 2 + W, H // 3 + H))
                leak = ImageChops.invert(leak).point(lambda v: int(v * k))
                fr = Image.composite(Image.new("RGBA", (W, H), (255, 200, 60, 255)), fr,
                                     leak.point(lambda v: int(v * 0.85)))
                fr = Image.blend(fr, Image.new("RGBA", (W, H), (255, 245, 200, 255)), 0.2 * k)

        out = fr.convert("RGB")
        if previews is not None:
            out.save(f"{dst}_{t:06.2f}.png")
        else:
            enc.stdin.write(out.tobytes())
            if idx % 300 == 0:
                print(f"{idx}/{len(times)}", file=sys.stderr, flush=True)
    if previews is None:
        enc.stdin.close()
        rd.kill()
        sys.exit(enc.wait())


if __name__ == "__main__":
    main()
