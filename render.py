# -*- coding: utf-8 -*-
"""
微信深色聊天 卡点 视频生成器

流程：深色微信聊天（逐条卡点弹出）→ 分段固定时间清屏 →「我」发一个视频气泡 →
气泡放大到全屏 → 图片按拍点切换（叠化）

用法：
 1) 把图片放进 photos/ 目录（按文件名排序，第一张会做视频气泡的封面）
 2) 可选：photos/avatar_l.png（对方头像）、avatar_r.png（自己头像）
 3) 可选：bgm.m4a 放同目录，会自动合成背景音乐
 4) 运行： py -3 render.py
 输出： out/微信聊天卡点.mp4
"""

import os
import glob
import subprocess
import functools
from PIL import Image, ImageDraw, ImageFont

# ============================ 可改配置 ============================
NAME = "晓东"           # 聊天标题
CLOCK = "13:14"         # 状态栏时间
BGM = "bgm.m4a"         # 留空字符串则不合成音乐

BEAT = 0.47             # 卡点间隔（实测 127.7 BPM）
FIRST_MSG = 0.57        # 第一段第一条出现时间（正好压在拍点上）
POP = 0.16              # 气泡弹出动画时长
VIDEO_LEN = "00:08"     # 视频气泡上显示的时长文字

# 三段对话：顺序排下去，段与段之间自动留 1 拍清屏
SEGMENTS = [
    [
        ("L", "你喜欢我吗"),
        ("R", "你猜"),
        ("L", "喜欢？"),
        ("R", "不对"),
        ("L", "不喜欢？"),
        ("R", "不对"),
        ("L", "这是啥意思？"),
        ("L", "你在耍我对不对？"),
        ("R", "不对"),
        ("L", "那就是喜欢我啦？"),
        ("R", "对吧？"),
        ("L", "到底对不对嘛"),
        ("R", "对"),
        ("L", "真的假的？"),
        ("R", "真的"),
    ],
    [
        ("L", "假的"),
        ("L", "假的"),
        ("L", "假的"),
        ("L", "假的"),
    ],
    [
        ("R", "真的"),
        ("R", "真的"),
        ("R", "真的"),
        ("R", "真的"),
    ],
    [

        ("L", "不喜欢"),
        ("L", "不喜欢"),
        ("L", "不喜欢"),
        ("L", "不喜欢"),
    ],
    [
        ("R", "喜欢"),
        ("R", "喜欢"),
        ("R", "喜欢"),
    ],
]
# ==================================================================

# 时间轴：段首 = 上一段首 + 条数*BEAT（保证每条都落在拍点上，段间空 1 拍清屏）
SCHEDULE = []
_t = FIRST_MSG
for _msgs in SEGMENTS:
    SCHEDULE.append((_t, _msgs))
    _t += len(_msgs) * BEAT
CHAT_END = _t                  # 聊天结束
VIDEO_T = CHAT_END             # 「我」发视频气泡
EXPAND_T = VIDEO_T + BEAT      # 气泡开始放大
FULL_T = EXPAND_T + BEAT       # 全屏图片开始

W, H = 1080, 1920
FPS = 60

ROOT = os.path.dirname(os.path.abspath(__file__))
PHOTO_DIR = os.path.join(ROOT, "photos")
OUT_DIR = os.path.join(ROOT, "out")
TMP_DIR = os.path.join(ROOT, "frames")

# 聊天正文用思源黑体 Medium（与原模板逐像素比对最接近：误差 0.128，微软雅黑 0.238）
FONT = r"C:\Windows\Fonts\Noto Sans SC Medium (TrueType).otf"
FONT_B = r"C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf"
FONT_TIME = r"C:\Windows\Fonts\msyhbd.ttc"      # 状态栏时间保持原样式
FONT_UI = r"C:\Windows\Fonts\seguisb.ttf"

BG = (17, 17, 17)
BUB_L = (43, 43, 43)
BUB_R = (61, 180, 117)
TXT_L = (237, 237, 237)
TXT_R = (12, 12, 12)
FIELD = (43, 43, 43)
ICON_C = (226, 226, 226)
DIV = (28, 28, 28)

PT = W / 375.0


def p(v):
    return int(round(v * PT))


@functools.lru_cache(maxsize=None)
def font(size, bold=False, ui=False):
    if ui:
        path = FONT_UI
    else:
        path = FONT_B if bold else FONT
    return ImageFont.truetype(path, size)


# ---------------------------- 界面尺寸（照原版量过） ----------------------------
AV_RAD = p(4)
MARGIN = p(11)
GAP = p(8)
FONT_SIZE = p(18)
PAD_X = p(8)
PAD_Y = p(6)
RAD = p(3)
ROW_GAP = p(14)

# 头像：正方形，边长 = 单行聊天气泡的高度（与气泡上下齐平，同原版）
AVATAR = int(FONT_SIZE * 1.36) + PAD_Y * 2

STATUS_H = p(44)
NAV_H = p(44)
INPUT_H = p(50)
HOME_H = p(32)
SINK = p(8)
STATUS_RIGHT = p(26)

CHAT_TOP = STATUS_H + NAV_H
CHAT_BOTTOM = H - HOME_H - INPUT_H + SINK

# 视频气泡尺寸（16:9）
VW = p(150)
VH = int(round(VW * 9 / 16.0))
VX = W - MARGIN - AVATAR - GAP - VW
VY = CHAT_BOTTOM - p(12) - VH

# 图片播放画幅：16:9，居中，上下留黑
BAND_W = W
BAND_H = int(round(W * 9 / 16.0))
BAND_Y = (H - BAND_H) // 2


# ---------------------------- 抗锯齿图标 ----------------------------
SS = 4


def icon_layer(size, draw_fn):
    big = size * SS
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    draw_fn(d, big / 2.0, big / 2.0, big / 2.0)
    return im.resize((size, size), Image.LANCZOS)


def _ring(d, cx, cy, r, k=1.0):
    """统一的细圆环（线宽约为直径的 6.5%）"""
    Rc = r * 0.94
    d.ellipse([cx - Rc, cy - Rc, cx + Rc, cy + Rc], outline=ICON_C,
              width=max(1, int(round(Rc * 0.16 * k))))


def icon_voice(d, cx, cy, r):
    """语音：细圆环 + 小菱形喇叭 + 两道粗声波弧（照原版逐像素量）"""
    Rc = r * 0.94
    _ring(d, cx, cy, r)
    # 菱形喇叭（左尖右圆）
    dx = cx - Rc * 0.26
    hw, hh = Rc * 0.10, Rc * 0.14
    d.polygon([(dx - hw, cy), (dx + hw * 0.85, cy - hh),
               (dx + hw, cy), (dx + hw * 0.85, cy + hh)], fill=ICON_C)
    # 两道弧，圆心与菱形重合
    ox = cx - Rc * 0.26
    w = max(1, int(round(Rc * 0.13)))
    for rr in (Rc * 0.37, Rc * 0.67):
        d.arc([ox - rr, cy - rr, ox + rr, cy + rr], start=-50, end=50, fill=ICON_C, width=w)


def icon_emoji(d, cx, cy, r):
    """表情：细圆环 + 两只实心眼 + 开口「D」形嘴（位置照原版量）"""
    Rc = r * 0.94
    _ring(d, cx, cy, r)
    er = Rc * 0.145
    for ex in (cx - Rc * 0.34, cx + Rc * 0.34):
        ey = cy - Rc * 0.41
        d.ellipse([ex - er, ey - er, ex + er, ey + er], fill=ICON_C)
    w = max(1, int(round(Rc * 0.145)))
    mw = Rc * 0.58
    top = cy + Rc * 0.02
    bot = top + Rc * 0.54
    d.line([(cx - mw, top), (cx + mw, top)], fill=ICON_C, width=w)
    d.arc([cx - mw, top - (bot - top), cx + mw, bot], start=0, end=180, fill=ICON_C, width=w)


def icon_plus(d, cx, cy, r):
    """加号：细圆环 + 十字"""
    Rc = r * 0.94
    _ring(d, cx, cy, r)
    w = max(1, int(round(Rc * 0.175)))
    a = Rc * 0.56
    d.line([(cx - a, cy), (cx + a, cy)], fill=ICON_C, width=w)
    d.line([(cx, cy - a), (cx, cy + a)], fill=ICON_C, width=w)


def draw_mic_small(img, cx, cy, s, color=(130, 130, 130)):
    """输入框里的小话筒"""
    size = int(s * 1.7)
    big = size * SS

    def fn(d, bx, by, br):
        bw = br * 0.24
        d.rounded_rectangle([bx - bw, by - br * 0.74, bx + bw, by - br * 0.74 + br * 0.76],
                            radius=bw, fill=color)
        d.arc([bx - br * 0.44, by - br * 0.40, bx + br * 0.44, by + br * 0.40],
              start=0, end=180, fill=color, width=max(1, int(round(br * 0.085))))
        d.line([(bx, by + br * 0.40), (bx, by + br * 0.66)], fill=color,
               width=max(1, int(round(br * 0.085))))

    layer = icon_layer(size, fn)
    img.paste(layer, (int(cx - size / 2), int(cy - size / 2)), layer)


# ---------------------------- 基础绘制 ----------------------------
def make_avatar(side):
    name = "avatar_l.png" if side == "L" else "avatar_r.png"
    path = os.path.join(PHOTO_DIR, name)
    size = AVATAR
    im = None
    if os.path.exists(path):
        try:
            im = Image.open(path).convert("RGB")
            w, h = im.size
            s = min(w, h)
            im = im.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2))
            im = im.resize((size, size), Image.LANCZOS)
        except Exception:
            im = None
    if im is None:
        base = Image.new("RGB", (size, size))
        d = ImageDraw.Draw(base)
        top = (246, 205, 168) if side == "L" else (206, 178, 214)
        bot = (240, 168, 176) if side == "L" else (160, 150, 205)
        for y in range(size):
            k = y / max(1, size - 1)
            d.line([(0, y), (size, y)],
                   fill=(int(top[0] + (bot[0] - top[0]) * k),
                         int(top[1] + (bot[1] - top[1]) * k),
                         int(top[2] + (bot[2] - top[2]) * k)))
        im = base
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=AV_RAD, fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def make_bubble(text, side):
    ft = font(FONT_SIZE)
    tmp = Image.new("RGBA", (8, 8))
    d = ImageDraw.Draw(tmp)
    bbox = d.textbbox((0, 0), text, font=ft)
    tw = bbox[2] - bbox[0]
    line_h = int(FONT_SIZE * 1.36)
    bw = tw + PAD_X * 2
    bh = line_h + PAD_Y * 2
    tail = p(5)
    layer = Image.new("RGBA", (bw + tail, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    color = BUB_L if side == "L" else BUB_R
    body_x0 = tail if side == "L" else 0
    d.rounded_rectangle([body_x0, 0, body_x0 + bw - 1, bh - 1], radius=RAD, fill=color)
    ty = int(bh * 0.34)          # 小尖角靠上（微信原版位置）
    th = p(4)
    if side == "L":
        d.polygon([(body_x0 + 1, ty - th), (0, ty), (body_x0 + 1, ty + th)], fill=color)
    else:
        d.polygon([(bw - 1, ty - th), (bw + tail - 1, ty), (bw - 1, ty + th)], fill=color)
    d.text((body_x0 + PAD_X - bbox[0],
            PAD_Y - bbox[1] + (line_h - (bbox[3] - bbox[1])) // 2 - p(1)),
           text, font=ft, fill=TXT_L if side == "L" else TXT_R)
    return layer, bh


def draw_status(img):
    dt = ImageDraw.Draw(img)
    dt.text((p(28), STATUS_H // 2 - p(11)), CLOCK,
            font=ImageFont.truetype(FONT_TIME, p(15)), fill=(235, 235, 235))

    s = SS
    strip = Image.new("RGBA", (W * s, STATUS_H * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(strip)
    cy = STATUS_H * s / 2.0
    white = (245, 245, 245)

    bw, bh, brad = p(24) * s, p(11.5) * s, p(3.6) * s
    bx1 = W * s - STATUS_RIGHT * s
    bx0 = bx1 - bw
    by0 = cy - bh / 2
    d.rounded_rectangle([bx0, by0, bx1, by0 + bh], radius=brad, outline=white,
                        width=max(1, int(round(p(1.1) * s))))
    inset = p(2.2) * s
    d.rounded_rectangle([bx0 + inset, by0 + inset, bx1 - inset, by0 + bh - inset],
                        radius=brad * 0.6, fill=white)
    nw, nh = p(1.6) * s, p(4.2) * s
    d.rounded_rectangle([bx1 + p(1) * s, cy - nh / 2, bx1 + p(1) * s + nw, cy + nh / 2],
                        radius=nw / 2, fill=white)

    gap, barw = p(2) * s, p(3) * s
    heights = [p(4.2) * s, p(6.6) * s, p(9.0) * s, p(11.4) * s]
    x = bx0 - p(7) * s
    bottom = cy + bh / 2
    for i in range(3, -1, -1):
        h = heights[i]
        d.rounded_rectangle([x - barw, bottom - h, x, bottom], radius=barw * 0.45, fill=white)
        x -= barw + gap

    strip = strip.resize((W, STATUS_H), Image.LANCZOS)
    img.paste(strip, (0, 0), strip)


def draw_nav(img):
    d = ImageDraw.Draw(img)
    y0 = STATUS_H
    cx, cy = p(24), y0 + NAV_H // 2
    d.line([(cx + p(3), cy - p(7)), (cx - p(3), cy)], fill=(225, 225, 225), width=p(2))
    d.line([(cx - p(3), cy), (cx + p(3), cy + p(7))], fill=(225, 225, 225), width=p(2))
    ft = font(p(17), True)
    bb = d.textbbox((0, 0), NAME, font=ft)
    d.text(((W - (bb[2] - bb[0])) / 2 - bb[0], cy - (bb[3] - bb[1]) / 2 - bb[1]), NAME, font=ft,
           fill=(235, 235, 235))
    d.line([(0, y0 + NAV_H), (W, y0 + NAV_H)], fill=DIV, width=1)


def draw_input(img):
    d = ImageDraw.Draw(img)
    y0 = CHAT_BOTTOM
    d.line([(0, y0), (W, y0)], fill=(31, 31, 31), width=1)
    cy = y0 + p(25)

    ic = icon_layer(p(23), icon_voice)
    img.paste(ic, (p(23) - p(23) // 2, cy - p(23) // 2), ic)

    fh = p(17)
    d.rounded_rectangle([p(45), cy - fh, p(293), cy + fh], radius=p(4), fill=FIELD)

    ic = icon_layer(p(23), icon_emoji)
    img.paste(ic, (p(313) - p(23) // 2, cy - p(23) // 2), ic)
    ic = icon_layer(p(23), icon_plus)
    img.paste(ic, (p(350) - p(23) // 2, cy - p(23) // 2), ic)

    d.rounded_rectangle([W // 2 - p(67), H - p(13), W // 2 + p(67), H - p(8)],
                        radius=p(3), fill=(225, 225, 225))


def base_frame():
    img = Image.new("RGB", (W, H), BG)
    draw_status(img)
    draw_nav(img)
    draw_input(img)
    return img


# ---------------------------- 消息布局 ----------------------------
def layout(msgs, bottom):
    rows = []
    y = bottom
    for side, text in reversed(msgs):
        layer, bh = make_bubble(text, side)
        row_h = max(bh, AVATAR)
        y -= row_h
        rows.append((y, layer, side, row_h))
        y -= ROW_GAP
    rows.reverse()
    return rows


def ease_out(x):
    return 1 - (1 - x) ** 3


def paste_pop(canvas, layer, bx, by, prog):
    """气泡弹出动画（缩放 + 淡入）"""
    if prog >= 1.0:
        canvas.paste(layer, (bx, by), layer)
        return
    sc_ = 0.86 + 0.14 * ease_out(prog)
    lw, lh = max(1, int(layer.width * sc_)), max(1, int(layer.height * sc_))
    sc = layer.resize((lw, lh), Image.LANCZOS)
    alpha = int(255 * min(1.0, prog / 0.55))
    if alpha < 255:
        a = sc.split()[3].point(lambda v: v * alpha // 255)
        sc.putalpha(a)
    canvas.paste(sc, (bx + (layer.width - lw) // 2, by + (layer.height - lh) + 1), sc)


def render_chat(t, msgs, seg_start, avatars, base, video=None):
    """video=(封面, 弹出进度) 时，在最后一条消息下面接一个视频气泡（不清屏）"""
    chat_h = CHAT_BOTTOM - CHAT_TOP
    canvas = Image.new("RGBA", (W, chat_h), (0, 0, 0, 0))
    bottom = CHAT_BOTTOM - p(12)
    if video is not None:
        bottom -= VH + ROW_GAP
    rows = layout(msgs, bottom)
    for i, (y, layer, side, row_h) in enumerate(rows):
        if y > CHAT_BOTTOM or (y + row_h) < CHAT_TOP + p(6):
            continue
        prog = 1.0
        if i == len(rows) - 1:
            t0 = seg_start + (len(msgs) - 1) * BEAT
            prog = min(1.0, max(0.0, (t - t0) / POP))
        bubble_y = y + (row_h - layer.height) // 2 - CHAT_TOP
        av_y = y + (row_h - AVATAR) // 2 - CHAT_TOP
        av = avatars[side]
        if side == "L":
            canvas.paste(av, (MARGIN, av_y), av)
            bx = MARGIN + AVATAR + GAP
        else:
            canvas.paste(av, (W - MARGIN - AVATAR, av_y), av)
            bx = W - MARGIN - AVATAR - GAP - layer.width
        paste_pop(canvas, layer, bx, bubble_y, prog)

    if video is not None:
        thumb, vprog = video
        vy = VY - CHAT_TOP
        canvas.paste(avatars["R"], (W - MARGIN - AVATAR, vy), avatars["R"])
        paste_pop(canvas, make_video_bubble(thumb, VW, VH, p(4)), VX, vy, vprog)

    img = base.copy()
    img.paste(canvas, (0, CHAT_TOP), canvas)
    return img


# ---------------------------- 视频气泡 ----------------------------
def cover_crop(im, w, h):
    k = max(w / im.width, h / im.height)
    im2 = im.resize((int(im.width * k + 0.5), int(im.height * k + 0.5)), Image.LANCZOS)
    l = (im2.width - w) // 2
    tp = (im2.height - h) // 2
    return im2.crop((l, tp, l + w, tp + h))


def make_video_bubble(thumb, w, h, radius):
    im = _fit_band(thumb).resize((w, h), Image.LANCZOS)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    layer.paste(im, (0, 0), mask)
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 42))
    ov.putalpha(mask.point(lambda v: v * 42 // 255))
    layer = Image.alpha_composite(layer, ov)

    # 播放键
    s2 = SS
    ic = Image.new("RGBA", (w * s2, h * s2), (0, 0, 0, 0))
    di = ImageDraw.Draw(ic)
    cx, cy = w * s2 / 2.0, h * s2 / 2.0
    rr = p(19) * s2
    di.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(255, 255, 255),
               width=max(1, int(round(p(1.8) * s2))))
    tt = p(9) * s2
    di.polygon([(cx - tt * 0.45, cy - tt), (cx - tt * 0.45, cy + tt), (cx + tt * 0.95, cy)],
               fill=(255, 255, 255))
    ic = ic.resize((w, h), Image.LANCZOS)
    layer = Image.alpha_composite(layer, ic)

    dl = ImageDraw.Draw(layer)
    fts = font(p(11), True)
    dl.text((p(8), h - p(9) - p(11)), VIDEO_LEN, font=fts, fill=(255, 255, 255))
    return layer


def render_expand(base, thumb, k):
    """视频气泡放大到 16:9 画幅（居中），界面同时压黑"""
    img = base.copy()
    dark = Image.new("RGB", (W, H), (0, 0, 0))
    img = Image.blend(img, dark, min(1.0, k * 1.45))
    rw = int(round(VW + (BAND_W - VW) * k))
    rh = int(round(VH + (BAND_H - VH) * k))
    rx = int(round(VX * (1 - k)))
    ry = int(round(VY + (BAND_Y - VY) * k))
    content = _fit_band(thumb).resize((rw, rh), Image.LANCZOS)
    rad = int(round(p(4) * (1 - k)))
    mask = Image.new("L", (rw, rh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, rw - 1, rh - 1], radius=max(0, rad), fill=255)
    layer = Image.new("RGBA", (rw, rh), (0, 0, 0, 0))
    layer.paste(content, (0, 0), mask)
    img.paste(layer, (rx, ry), layer)
    return img


# ---------------------------- 图片来源 ----------------------------
def load_photos():
    files = []
    for ext in ("jpg", "jpeg", "png", "webp", "bmp"):
        files += glob.glob(os.path.join(PHOTO_DIR, "*." + ext))
        files += glob.glob(os.path.join(PHOTO_DIR, "*." + ext.upper()))
    files = [f for f in sorted(set(files)) if not os.path.basename(f).startswith("avatar_")]
    imgs = []
    for f in files:
        try:
            im = Image.open(f).convert("RGB")
            k = min(BAND_W / im.width, BAND_H / im.height)
            if k < 1.0:
                im = im.resize((max(1, int(im.width * k + 0.5)),
                                max(1, int(im.height * k + 0.5))), Image.LANCZOS)
            imgs.append(im)
        except Exception:
            pass
    if not imgs:
        hues = [(58, 44, 82), (34, 70, 92), (86, 46, 60), (40, 78, 66)]
        for i, c in enumerate(hues):
            im = Image.new("RGB", (BAND_W, BAND_H), c)
            d = ImageDraw.Draw(im)
            for y in range(0, BAND_H, 2):
                kk = y / BAND_H
                f = 2.0 - 1.7 * kk
                d.rectangle([0, y, BAND_W, y + 2],
                            fill=(min(255, int(c[0] * f)), min(255, int(c[1] * f)),
                                  min(255, int(c[2] * f))))
            hl = Image.new("RGBA", (BAND_W, BAND_H), (0, 0, 0, 0))
            dh = ImageDraw.Draw(hl)
            dh.polygon([(0, 0), (BAND_W * 0.55, 0), (0, BAND_H * 0.55)],
                       fill=(255, 255, 255, 16))
            im = Image.alpha_composite(im.convert("RGBA"), hl).convert("RGB")
            d = ImageDraw.Draw(im)
            ft = font(p(22), True)
            txt = "第 %d 张 · 换成你的照片" % (i + 1)
            bb = d.textbbox((0, 0), txt, font=ft)
            d.text(((BAND_W - (bb[2] - bb[0])) / 2, BAND_H // 2 - (bb[3] - bb[1]) / 2),
                   txt, font=ft, fill=(255, 255, 255))
            imgs.append(im)
    return imgs


FADE = 0.16 / BEAT      # 叠化时长（占一拍的比例）


def _fit_band(im, z=1.0):
    """图片按原比例居中放进 16:9 画幅，多余部分填黑（不裁不拉伸）"""
    canvas = Image.new("RGB", (BAND_W, BAND_H), (0, 0, 0))
    k = min(BAND_W / im.width, BAND_H / im.height) * z
    w, h = max(1, int(im.width * k)), max(1, int(im.height * k))
    im2 = im.resize((w, h), Image.LANCZOS)
    canvas.paste(im2, ((BAND_W - w) // 2, (BAND_H - h) // 2))
    return canvas


def _sm(x):
    """smoothstep：起停都带缓动，比线性顺滑"""
    x = 0.0 if x < 0 else (1.0 if x > 1 else x)
    return x * x * (3 - 2 * x)


def photo_frame(t, photos, t_start, span=None):
    """span = 图片段总时长；按张数均分，几张照片都能铺满，不循环重复
    动效：缓推/缓拉交替 + 换图时「缩放+上滑」软入，比纯叠化更有层次"""
    n = len(photos)
    step = (span / n) if span else BEAT
    d = max(0.0, t - t_start)
    idx = min(n - 1, int(d / step))
    local = (d - idx * step) / step
    tr = min(0.30, step * 0.52)          # 换图动效时长

    def z_of(i, k):
        if i % 2 == 0:
            return 1.00 + 0.05 * _sm(k)      # 缓推近
        return 1.05 - 0.05 * _sm(k)          # 缓拉远

    cur = _fit_band(photos[idx], z_of(idx, local))
    tt = local * step
    if idx > 0 and tt < tr:
        p = _sm(tt / tr)
        prev = _fit_band(photos[idx - 1], z_of(idx - 1, 1.0))
        cur = _fit_band(photos[idx], z_of(idx, local) * (1.0 + 0.04 * (1.0 - p)))
        dy = int(round(18 * (1.0 - p)))       # 新图自下而上落位
        out = prev.copy()
        out.paste(cur, (0, dy), Image.new("L", (BAND_W, BAND_H), int(255 * p)))
        return out
    return cur


def segment_end(start, msgs):
    """最后一条出现后 0.5 拍清屏"""
    return start + (len(msgs) - 1) * BEAT + BEAT * 0.5


# ---------------------------- 主流程 ----------------------------
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(TMP_DIR, exist_ok=True)
    os.makedirs(PHOTO_DIR, exist_ok=True)

    avatars = {"L": make_avatar("L"), "R": make_avatar("R")}
    base = base_frame()
    photos = load_photos()

    audio = os.path.join(ROOT, BGM) if BGM else ""
    has_audio = bool(audio) and os.path.exists(audio)
    duration = 22.15 if has_audio else FULL_T + len(photos) * BEAT
    total = int(duration * FPS)

    print("聊天结束 %.2fs  视频气泡 %.2fs  全屏 %.2fs  总长 %.2fs"
          % (CHAT_END, VIDEO_T, FULL_T, duration))

    for i in range(total):
        t = i / FPS
        img = base.copy()
        if t < VIDEO_T:
            for idx, (start, msgs) in enumerate(SCHEDULE):
                end = VIDEO_T if idx == len(SCHEDULE) - 1 else segment_end(start, msgs)
                if start <= t < end:
                    k = 0
                    while k < len(msgs) and start + k * BEAT <= t + 1e-6:
                        k += 1
                    if k > 0:
                        img = render_chat(t, msgs[:k], start, avatars, base)
                    break
        elif t < EXPAND_T:
            last_start, last_msgs = SCHEDULE[-1]
            img = render_chat(t, last_msgs, last_start, avatars, base,
                              video=(photos[0], (t - VIDEO_T) / POP))
        elif t < FULL_T:
            k = ease_out((t - EXPAND_T) / (FULL_T - EXPAND_T))
            img = render_expand(base, photos[0], k)
        else:
            frame = photo_frame(t, photos, FULL_T, duration - FULL_T)
            img = Image.new("RGB", (W, H), (0, 0, 0))
            img.paste(frame, (0, BAND_Y))
        img.save(os.path.join(TMP_DIR, "%05d.png" % i), compress_level=1)
        if i % 60 == 0:
            print("frame %d/%d" % (i, total))

    ff = get_ffmpeg()
    out = os.path.join(OUT_DIR, "微信聊天卡点.mp4")
    tmp_v = os.path.join(OUT_DIR, "_v.mp4")
    # 分两步编码：先只压视频（单输入，内存占用低），再混音
    cmd = [ff, "-y", "-loglevel", "error", "-framerate", str(FPS),
           "-start_number", "0", "-i", os.path.join(TMP_DIR, "%05d.png"),
           "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
           "-preset", "veryfast", "-threads", "2", "-filter_threads", "1", tmp_v]
    subprocess.run(cmd, check=True)
    if has_audio:
        cmd2 = [ff, "-y", "-loglevel", "error", "-i", tmp_v, "-i", audio,
                "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "160k", "-shortest",
                "-movflags", "+faststart", out]
        subprocess.run(cmd2, check=True)
        try:
            os.remove(tmp_v)
        except OSError:
            pass
    else:
        os.replace(tmp_v, out)
    print("done:", out)


def get_ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


if __name__ == "__main__":
    main()
