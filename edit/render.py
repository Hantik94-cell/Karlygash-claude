"""Референс стиліндегі монтаж: алтын карточкалар + 2-3 сөзден тұратын субтитрлер.

Қолданылуы:
    python3 render.py <материал.mov> <whisper_raw.json> <шығыс.mp4> [--preview SEC]
"""
import json, math, re, subprocess, sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from script import LINES, CARDS

W, H, FPS = 1080, 1920, 30
MDIR = "/usr/share/fonts/opentype/montserrat/"
F = lambda name, size: ImageFont.truetype(MDIR + f"Montserrat-{name}.otf", size)
SYM = lambda size: ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)

WHITE = (255, 255, 255, 255)
GOLD = (241, 197, 92, 255)
GOLD_TOP, GOLD_BOT = (255, 228, 150), (196, 145, 55)
CARD_BG = (17, 14, 11, 236)
PILL_BG = (28, 20, 14, 165)

CARD_CY = 1235      # карточка ортасы (бет пен иықтан төмен)
CAP_CY = 1490       # субтитр ортасы


# ---------- уақыт: түзетілген мәтін бөліктерін whisper сөздеріне байлау ----------
def norm(s):
    return re.sub(r"[^\w]", "", s.lower())


def chunk_times(seg, line):
    words = seg["words"]
    # whisper сөздері бойынша кумулятивті әріп үлесі -> уақыт
    lens = [max(1, len(norm(w["w"]))) for w in words]
    tot = sum(lens)
    pts, acc = [(0.0, words[0]["s"])], 0
    for w, l in zip(words, lens):
        pts.append(((acc + l * 0.15) / tot, w["s"]))
        acc += l
        pts.append((acc / tot, w["e"]))

    def t_at(f):
        for (f0, t0), (f1, t1) in zip(pts, pts[1:]):
            if f <= f1:
                return t0 if f1 == f0 else t0 + (t1 - t0) * (f - f0) / (f1 - f0)
        return pts[-1][1]

    chunks = [c.strip() for c in line.split("|")]
    clens = [max(1, len(norm(c.replace("*", "")))) for c in chunks]
    ctot, acc, out = sum(clens), 0, []
    for c, l in zip(chunks, clens):
        out.append([c, t_at(acc / ctot)])
        acc += l
    for i, c in enumerate(out):
        c.append(out[i + 1][1] if i + 1 < len(out) else seg["end"] + 0.12)
    out[0][1] = min(out[0][1], seg["start"] + 0.05)
    return out


# ---------- сурет примитивтері ----------
def gold_text(text, font, stroke=0):
    """Вертикаль алтын градиентті мәтін."""
    bb = font.getbbox(text, stroke_width=stroke)
    w, h = bb[2] - bb[0] + 4, bb[3] - bb[1] + 4
    mask = Image.new("L", (w, h))
    ImageDraw.Draw(mask).text((-bb[0] + 2, -bb[1] + 2), text, font=font, fill=255)
    grad = Image.new("RGBA", (w, h))
    gd = ImageDraw.Draw(grad)
    for y in range(h):
        k = y / max(1, h - 1)
        gd.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * k) for a, b in zip(GOLD_TOP, GOLD_BOT)) + (255,))
    out = Image.new("RGBA", (w, h))
    if stroke:
        sm = Image.new("L", (w, h))
        ImageDraw.Draw(sm).text((-bb[0] + 2, -bb[1] + 2), text, font=font, fill=255,
                                stroke_width=stroke, stroke_fill=255)
        out.paste((40, 24, 8, 255), (0, 0), sm)
    out.paste(grad, (0, 0), mask)
    return out


def plain_text(text, font, fill=WHITE, spacing=0):
    if spacing:
        parts = [plain_text(ch, font, fill) if ch != " " else Image.new("RGBA", (int(font.size * 0.3), 1))
                 for ch in text]
        w = sum(p.width for p in parts) + spacing * (len(parts) - 1)
        h = max(p.height for p in parts)
        im, x = Image.new("RGBA", (w, h)), 0
        for p in parts:
            im.paste(p, (x, h - p.height), p)
            x += p.width + spacing
        return im
    bb = font.getbbox(text)
    asc, desc = font.getmetrics()
    im = Image.new("RGBA", (bb[2] - bb[0] + 4, asc + desc))
    ImageDraw.Draw(im).text((-bb[0] + 2, 0), text, font=font, fill=fill)
    return im


def with_shadow(im, radius=18, alpha=150, off=(0, 8), pad=40):
    out = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2))
    sh = Image.new("L", out.size)
    sh.paste(im.getchannel("A").point(lambda a: a * alpha // 255), (pad + off[0], pad + off[1]))
    sh = sh.filter(ImageFilter.GaussianBlur(radius))
    out.paste((0, 0, 0, 255), (0, 0), sh)
    out.alpha_composite(im, (pad, pad))
    return out


def box(w, h, r=28, border=3, fill=CARD_BG):
    im = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, w - 1, h - 1], r, fill=(210, 165, 78, 255))
    d.rounded_rectangle([border, border, w - 1 - border, h - 1 - border], r - border, fill=fill)
    # жоғарғы шетіндегі жылтыр
    hl = Image.new("RGBA", (w, h))
    ImageDraw.Draw(hl).rounded_rectangle([border, border, w - 1 - border, h // 2], r - border,
                                         fill=(255, 235, 190, 14))
    im.alpha_composite(hl)
    return im


def vstack(items, gap=6):
    w = max(i.width for i in items)
    h = sum(i.height for i in items) + gap * (len(items) - 1)
    im, y = Image.new("RGBA", (w, h)), 0
    for i in items:
        im.alpha_composite(i, ((w - i.width) // 2, y))
        y += i.height + gap
    return im


def hstack(items, gap=14, align="center"):
    w = sum(i.width for i in items) + gap * (len(items) - 1)
    h = max(i.height for i in items)
    im, x = Image.new("RGBA", (w, h)), 0
    for i in items:
        y = (h - i.height) // 2 if align == "center" else 0
        im.alpha_composite(i, (x, y))
        x += i.width + gap
    return im


def on_box(content, px=44, py=30, **kw):
    b = box(content.width + px * 2, content.height + py * 2, **kw)
    b.alpha_composite(content, (px, py))
    return b


# ---------- карточкалар ----------
def make_card(c):
    k = c["kind"]
    if k == "title":
        t = gold_text(c["title"], F("Black", 62))
        s = plain_text(c["sub"], F("Bold", 44))
        return with_shadow(on_box(vstack([t, s], 10), 52, 34))
    if k == "badge":
        ic = Image.new("RGBA", (96, 96))
        d = ImageDraw.Draw(ic)
        d.ellipse([0, 0, 95, 95], fill=(222, 176, 82, 255))
        f = SYM(52)
        bb = d.textbbox((0, 0), c["icon"], font=f)
        d.text(((96 - (bb[2] - bb[0])) / 2 - bb[0], (96 - (bb[3] - bb[1])) / 2 - bb[1]),
               c["icon"], font=f, fill=(25, 18, 10, 255))
        lab = plain_text(c["label"], F("ExtraBold", 26), GOLD, spacing=4)
        txt = plain_text(c["text"], F("ExtraBold", 48))
        col = Image.new("RGBA", (max(lab.width, txt.width), lab.height + txt.height + 2))
        col.alpha_composite(lab, (0, 0))
        col.alpha_composite(txt, (0, lab.height + 2))
        return with_shadow(on_box(hstack([ic, col], 24), 32, 26))
    if k in ("stat", "steps"):
        boxes = []
        for num, lab in c["items"]:
            n = gold_text(num, F("Black", 96 if k == "stat" else 72))
            l = plain_text(lab, F("ExtraBold", 28 if k == "stat" else 24), spacing=3)
            boxes.append(on_box(vstack([n, l], 4), 40, 24, r=24))
        return with_shadow(hstack(boxes, 18))
    if k == "big":
        t = gold_text(c["title"], F("Black", 130), stroke=5)
        s = plain_text(c["sub"], F("Black", 46), spacing=3)
        s = on_box(s, 22, 8, r=14, border=0, fill=(20, 14, 10, 200))
        return with_shadow(vstack([t, s], 2), radius=22, alpha=170)
    raise ValueError(k)


# ---------- субтитр ----------
def make_caption(chunk):
    parts = re.split(r"(\*[^*]+\*)", chunk)
    size = 60
    while True:
        f = F("ExtraBold", size)
        segs = [(p.strip("*"), GOLD if p.startswith("*") else WHITE) for p in parts if p]
        line = Image.new("RGBA", (1, 1))
        ims = []
        for txt, col in segs:
            if txt.strip():
                ims.append(plain_text(txt.strip(), f, col))
        # бөліктер арасындағы бос орын
        line = hstack(ims, gap=int(size * 0.26))
        if line.width <= 940 or size <= 40:
            break
        size -= 4
    pill = Image.new("RGBA", (line.width + 52, line.height + 22))
    ImageDraw.Draw(pill).rounded_rectangle([0, 0, pill.width - 1, pill.height - 1], 20, fill=PILL_BG)
    sh = Image.new("RGBA", line.size)
    sh.paste((0, 0, 0, 110), (0, 0), line.getchannel("A"))
    pill.alpha_composite(sh.filter(ImageFilter.GaussianBlur(3)), (26, 13))
    pill.alpha_composite(line, (26, 11))
    return pill


# ---------- анимация ----------
def ease_back(x, s=1.9):
    x -= 1
    return 1 + (s + 1) * x ** 3 + s * x ** 2


def pop(t, t0, t1, din=0.24, dout=0.14, s0=0.78):
    if t < t0 or t > t1:
        return None
    a = min(1, (t - t0) / din)
    sc = s0 + (1 - s0) * ease_back(a)
    alpha = min(1, a * 2.2)
    if t > t1 - dout:
        k = (t1 - t) / dout
        alpha *= k
        sc *= 0.94 + 0.06 * k
    return sc, alpha


def place(frame, im, cx, cy, sc, alpha):
    if alpha <= 0.01:
        return
    if abs(sc - 1) > 0.005:
        im = im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.BILINEAR)
    if alpha < 0.999:
        im = im.copy()
        im.putalpha(im.getchannel("A").point(lambda a: int(a * alpha)))
    frame.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))


def main():
    src, raw, dst = sys.argv[1:4]
    preview = float(sys.argv[sys.argv.index("--preview") + 1]) if "--preview" in sys.argv else None
    segs = json.load(open(raw))
    assert len(segs) == len(LINES), (len(segs), len(LINES))

    caps = []
    for seg, line in zip(segs, LINES):
        for text, t0, t1 in chunk_times(seg, line):
            caps.append((t0, t1, make_caption(text)))
    for i in range(len(caps) - 1):  # қабаттаспасын
        t0, t1, im = caps[i]
        caps[i] = (t0, min(t1, caps[i + 1][0]), im)
    cards = [(c["t0"], c["t1"], make_card(c)) for c in CARDS]

    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "csv=p=0", src]))
    if preview is not None:
        dur = 1 / FPS
    n = int(round(dur * FPS))

    grade = ("scale=1080:1920:flags=lanczos,fps=30,"
             "eq=contrast=1.07:saturation=1.10:gamma=0.98,"
             "colorbalance=rs=0.04:gs=0.01:bs=-0.05:rm=0.03:bm=-0.04,"
             "vignette=angle=PI/5:mode=forward")
    seek = ["-ss", str(preview)] if preview is not None else []
    cmd = ["ffmpeg", "-v", "error", "-y", *seek, "-i", src,
           "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-filter_complex", f"[0:v]{grade}[bg];[bg][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
           "-map", "[v]", "-map", "0:a?",
           "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-maxrate", "6M", "-bufsize", "12M", "-profile:v", "high",
           "-c:a", "aac", "-b:a", "192k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
           "-movflags", "+faststart", "-t", f"{dur:.3f}", dst]
    if preview is not None:  # бір кадрды PNG ретінде
        cmd = cmd[:cmd.index("-map")] + ["-map", "[v]", "-frames:v", "1", dst]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        t = (preview if preview is not None else 0) + i / FPS
        fr = Image.new("RGBA", (W, H))
        for t0, t1, im in cards:
            r = pop(t, t0, t1)
            if r:
                place(fr, im, W / 2, CARD_CY, *r)
        for t0, t1, im in caps:
            r = pop(t, t0, t1, din=0.12, dout=0.0001, s0=0.9)
            if r:
                place(fr, im, W / 2, CAP_CY, *r)
        p.stdin.write(fr.tobytes())
        if i % 300 == 0:
            print(f"{i}/{n}", file=sys.stderr, flush=True)
    p.stdin.close()
    sys.exit(p.wait())


if __name__ == "__main__":
    main()
