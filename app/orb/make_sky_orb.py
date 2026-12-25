"""Builds the orb pictures from sky.webp (run again after changing the picture):
orb_sky.png (the bar's animation frames), tray.ico (the small icon) and web/sky.png (the settings app).
The look: a round window where the clouds drift slowly behind a glass lens."""
import os
import numpy as np
from PIL import Image, ImageEnhance

HERE = os.path.dirname(os.path.abspath(__file__))
FRAMES, COLS, CELL = 240, 16, 72



def drawn_sky():
    """A sky of our own, for copies without sky.webp: purple down to orange, with soft clouds."""
    W, H = 736, 1308
    rng = np.random.default_rng(11)

    def noise(cw, ch):                                                              # smooth random patches, wider than tall
        small = Image.fromarray((rng.random((H // ch + 3, W // cw + 3)) * 255).astype(np.uint8))
        return np.asarray(small.resize((W + cw * 3, H + ch * 3), Image.Resampling.BICUBIC), np.float32)[ch:ch + H, cw:cw + W] / 255

    heap = noise(200, 120) * 0.50 + noise(90, 55) * 0.32 + noise(36, 24) * 0.18
    y = np.linspace(0, 1, H)
    air = np.stack([np.interp(y, [0, 0.5, 1], c) for c in ((104, 166, 250), (98, 142, 186), (170, 204, 172))], 1)[:, None, :]
    lit = np.stack([np.interp(y, [0, 0.5, 1], c) for c in ((206, 240, 255), (160, 172, 200), (196, 182, 130))], 1)[:, None, :]
    amount = np.clip((heap - 0.46) / 0.22, 0, 1)
    amount = (amount * amount * (3 - 2 * amount))[..., None]
    return Image.fromarray(np.clip(air * (1 - amount) + lit * amount, 0, 255).astype(np.uint8), "RGB")


PICTURE = os.path.join(HERE, "sky.webp")
sky = Image.open(PICTURE).convert("RGB") if os.path.isfile(PICTURE) else drawn_sky()
w, h = sky.size
part = sky.crop((0, int(h * 0.26), w, int(h * 0.96)))                                # purple sky with lit clouds
part = ImageEnhance.Contrast(ImageEnhance.Color(part).enhance(1.3)).enhance(1.3)     # stronger, so the clouds show when tiny
tex = np.asarray(part, dtype=np.float32)
TH, TW = tex.shape[:2]


def ball(turn, size):
    """One picture of the orb, `turn` = 0..1 of the drift's round trip."""
    n = size * 4                                                                    # drawn big, then shrunk, for a smooth edge
    y, x = (np.mgrid[0:n, 0:n] + 0.5) / n * 2 - 1
    r2 = x * x + y * y
    r = np.sqrt(r2)
    # the part of the sky seen through the lens wanders on a closed path, and bends a little near the edge
    view = TW * 0.62
    cx = TW / 2 + (TW - view) * 0.45 * np.sin(2 * np.pi * turn)
    cy = TH / 2 + (TH - view) * 0.40 * np.cos(2 * np.pi * turn)
    bend = 0.86 + 0.14 * np.clip(r, 0, 1) ** 6
    fx = np.clip(cx + x * bend * view / 2, 0, TW - 1.001)
    fy = np.clip(cy + y * bend * view / 2, 0, TH - 1.001)
    x0, y0 = fx.astype(int), fy.astype(int)
    ax, ay = (fx - x0)[..., None], (fy - y0)[..., None]
    col = ((tex[y0, x0] * (1 - ax) + tex[y0, x0 + 1] * ax) * (1 - ay)
           + (tex[y0 + 1, x0] * (1 - ax) + tex[y0 + 1, x0 + 1] * ax) * ay)

    def add(colour, amount):
        nonlocal col
        a = np.clip(amount, 0, 1)[..., None]
        col = col * (1 - a) + np.array(colour, np.float32) * a

    def smooth(a, b, v):
        t = np.clip((v - a) / (b - a), 0, 1)
        return t * t * (3 - 2 * t)

    towards = (x * 0.64 + y * 0.77) / np.maximum(r, 1e-6)                           # -1 top left ... +1 bottom right
    add((64, 40, 124), smooth(0.62, 1.0, r) * 0.38)                                 # the lens is deeper in colour near its edge
    # the glass: a bright crescent top left, a thinner one bottom right, a fine rim all round
    crescent = smooth(0.70, 0.90, r) * (1 - smooth(0.91, 0.97, r))
    add((255, 255, 255), crescent * smooth(0.35, 1.0, -towards) * 0.95)
    add((255, 236, 224), crescent * smooth(0.55, 1.0, towards) * 0.60)
    add((255, 250, 255), smooth(0.92, 0.98, r) * (0.35 + 0.30 * np.abs(towards)))
    # a soft gloss over the upper half
    add((255, 255, 255), np.exp(-(((x + 0.18) / 0.55) ** 2 + ((y + 0.52) / 0.30) ** 2)) * 0.34)
    rgba = np.dstack([np.clip(col, 0, 255), np.where(r2 <= 1, 255, 0)]).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA").resize((size, size), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    sheet = Image.new("RGBA", (COLS * CELL, (FRAMES // COLS) * CELL), (0, 0, 0, 0))
    for i in range(FRAMES):
        sheet.paste(ball(i / FRAMES, CELL - 2), ((i % COLS) * CELL + 1, (i // COLS) * CELL + 1))
    sheet.save(os.path.join(HERE, "orb_sky.png"), optimize=True)
    ball(0.0, 256).save(os.path.join(HERE, "tray.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])
    part.resize((368, int(368 * TH / TW)), Image.Resampling.LANCZOS).save(os.path.join(HERE, "..", "web", "sky.png"), optimize=True)
