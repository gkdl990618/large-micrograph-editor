"""벡터 그리기 (Skia): 스케일바·글씨·테두리·도형·레이아웃 라벨
화면 미리보기와 저장 파일 모두 같은 함수로 그려서 결과가 똑같이 보임
"""
import math

import numpy as np
import skia

from .util import hex_rgb
from .model import HEADK, hz_w, hz_l

RGBA = skia.ColorType.kRGBA_8888_ColorType
PREMUL = skia.AlphaType.kPremul_AlphaType
UNPREMUL = skia.AlphaType.kUnpremul_AlphaType

_TF = {}
_FALLBACK = {}
_FM = None


def color(h, a=1.0):
    r, g, b = hex_rgb(h)
    return skia.Color4f(r / 255, g / 255, b / 255, max(0.0, min(1.0, a))).toColor()


def surface(w, h):
    info = skia.ImageInfo.Make(max(1, int(w)), max(1, int(h)), RGBA, PREMUL)
    return skia.Surface.MakeRaster(info)


def snapshot_rgba(surf, unpremul=True):
    img = surf.makeImageSnapshot()
    return img.toarray(colorType=RGBA, alphaType=UNPREMUL if unpremul else PREMUL)


def image_from_rgba(a):
    """numpy (h,w,4) uint8 (불투명이거나 비곱셈 알파) → skia.Image"""
    a = np.ascontiguousarray(a)
    return skia.Image.fromarray(a, colorType=RGBA, alphaType=UNPREMUL)


def _style(bold, italic):
    return skia.FontStyle(skia.FontStyle.kBold_Weight if bold else skia.FontStyle.kNormal_Weight,
                          skia.FontStyle.kNormal_Width,
                          skia.FontStyle.kItalic_Slant if italic else skia.FontStyle.kUpright_Slant)


def typeface(family, bold=False, italic=False):
    key = (family, bool(bold), bool(italic))
    tf = _TF.get(key)
    if tf is None:
        tf = skia.Typeface(family or 'Arial', _style(bold, italic))
        if tf is None:
            tf = skia.Typeface('', _style(bold, italic))
        _TF[key] = tf
    return tf


def _fallback(ch, family, bold, italic):
    global _FM
    key = (ch, family, bool(bold), bool(italic))
    if key in _FALLBACK:
        return _FALLBACK[key]
    tf = None
    try:
        if _FM is None:
            _FM = skia.FontMgr()
        tf = _FM.matchFamilyStyleCharacter(family or '', _style(bold, italic), ['ko', 'ja', 'zh'], ord(ch))
    except Exception:
        tf = None
    _FALLBACK[key] = tf
    return tf


def _runs(text, family, bold, italic):
    """글꼴에 없는 글자(한글 등)는 대체 글꼴로 나눠 그림"""
    tf0 = typeface(family, bold, italic)
    out = []
    for ch in text:
        t = tf0
        if not ch.isspace() and tf0.unicharToGlyph(ord(ch)) == 0:
            t = _fallback(ch, family, bold, italic) or tf0
        if out and out[-1][1] is t:
            out[-1][0] += ch
        else:
            out.append([ch, t])
    return out


def measure(text, family, size, bold=False, italic=False):
    """글씨 크기: (tl, tw, ta, td, adv). tl은 원점에서 잉크 왼쪽 끝까지(음수면 오른쪽), tw는 잉크 폭,
    ta·td는 기준선 위·아래 높이 (canvas measureText의 actualBoundingBox와 같은 의미)"""
    x, L, R, T, B = 0.0, None, None, None, None
    for run, tf in _runs(text, family, bold, italic):
        f = skia.Font(tf, size)
        b = skia.Rect()
        adv = f.measureText(run, skia.TextEncoding.kUTF8, b)
        if not b.isEmpty():
            L = b.left() + x if L is None else min(L, b.left() + x)
            R = b.right() + x if R is None else max(R, b.right() + x)
            T = b.top() if T is None else min(T, b.top())
            B = b.bottom() if B is None else max(B, b.bottom())
        x += adv
    if L is None:
        return 0, 0, int(math.ceil(size * 0.72)), 0, x
    tl = -L
    return tl, int(math.ceil(tl + R)), int(math.ceil(-T)), int(math.ceil(max(0.0, B))), x


def draw_text(c, text, x, y, family, size, bold, italic, fill, stroke=None, stroke_w=0):
    """기준선 (x, y)에 글씨를 그림 (stroke: 외곽선 색)"""
    runs = _runs(text, family, bold, italic)
    if stroke and stroke_w > 0:
        p = skia.Paint(AntiAlias=True, Color=stroke, Style=skia.Paint.kStroke_Style, StrokeWidth=stroke_w,
                       StrokeJoin=skia.Paint.kRound_Join)
        xx = x
        for run, tf in runs:
            f = skia.Font(tf, size)
            f.setSubpixel(True)
            c.drawString(run, xx, y, f, p)
            xx += f.measureText(run)
    p = skia.Paint(AntiAlias=True, Color=fill)
    xx = x
    for run, tf in runs:
        f = skia.Font(tf, size)
        f.setSubpixel(True)
        c.drawString(run, xx, y, f, p)
        xx += f.measureText(run)


def fill_rect(c, x, y, w, h, col):
    if w <= 0 or h <= 0:
        return
    c.drawRect(skia.Rect.MakeXYWH(x, y, w, h), skia.Paint(Color=col, AntiAlias=False))


# ------------------------------------------------------------------ 스케일바
def draw_bar_marks(c, g, B, T):
    """막대·외곽선·글씨 (배경 박스 제외)"""
    rects = []
    if g.get('line', True):
        rects = [(g['bx'], g['by'] + g['lineY'], g['L'], g['t'])]
        if B['style'] != 'bar':
            rects += [(g['bx'], g['by'], g['t'], g['bh']), (g['bx'] + g['L'] - g['t'], g['by'], g['t'], g['bh'])]
    o = g['o']
    if o:
        oc = color(B['outlineColor'])
        for r in rects:
            fill_rect(c, r[0] - o, r[1] - o, r[2] + 2 * o, r[3] + 2 * o, oc)
    bc = color(B['color'])
    for r in rects:
        fill_rect(c, r[0], r[1], r[2], r[3], bc)
    if T['show'] and g['txt']:
        x, y = g['tx'] + g['tl'], g['ty'] + g['ta']
        draw_text(c, g['txt'], x, y, T['font'], g['fs'], T['bold'], False, color(T['color']),
                  stroke=color(B['outlineColor']) if o else None, stroke_w=o * 2)


def draw_bar(c, g, B, T, BG, k):
    """layout_bar로 계산한 배치(출력 px 좌표)대로 스케일바를 그림"""
    if not g:
        return
    if BG['on']:
        c.drawRect(skia.Rect.MakeXYWH(g['gx'], g['gy'], g['gw'], g['gh']),
                   skia.Paint(Color=color(BG['color'], BG['alpha'])))
    if B.get('shOn') and B.get('shAlpha', 0) > 0:
        sb = max(0.0, B['shBlur'] * k)
        f = skia.ImageFilters.DropShadow(B['shDx'] * k, B['shDy'] * k, sb / 2, sb / 2,
                                         color(B['shColor'], B['shAlpha']))
        c.saveLayer(None, skia.Paint(ImageFilter=f))
        draw_bar_marks(c, g, B, T)
        c.restore()
    else:
        draw_bar_marks(c, g, B, T)


def draw_border(c, W, H, bd, k):
    """사진 가장자리 안쪽 테두리 (출력 크기는 그대로)"""
    if not bd or not bd.get('on') or not (bd.get('w', 0) > 0):
        return
    t = max(1, int(round(bd['w'] * k)))
    col = color(bd['color'])
    fill_rect(c, 0, 0, W, t, col)
    fill_rect(c, 0, H - t, W, t, col)
    fill_rect(c, 0, t, t, H - 2 * t, col)
    fill_rect(c, W - t, t, t, H - 2 * t, col)


# ------------------------------------------------------------------ 도형
def _dash(ds, lw):
    if ds == 'dash':
        return skia.DashPathEffect.Make([lw * 3, lw * 2], 0)
    if ds == 'dot':
        return skia.DashPathEffect.Make([0.001, lw * 2], 0)
    return None


def arrow_head(c, typ, tx, ty, ang, L, W, lw, col):
    """(tx,ty)=끝점, ang=선 방향(끝을 향함). 반환: 선을 끝낼 위치까지의 거리"""
    if typ == 'none' or not typ:
        return 0.0
    co, si = math.cos(ang), math.sin(ang)
    P = lambda a, b: (tx - a * co + b * si, ty - a * si - b * co)
    fill = skia.Paint(AntiAlias=True, Color=col)

    def poly(pts):
        p = skia.Path()
        p.moveTo(*pts[0])
        for q in pts[1:]:
            p.lineTo(*q)
        p.close()
        c.drawPath(p, fill)

    if typ == 'tri':
        poly([P(0, 0), P(L, W), P(L, -W)])
        return L * 0.85
    if typ == 'stealth':
        poly([P(0, 0), P(L, W), P(L * 0.6, 0), P(L, -W)])
        return L * 0.55
    if typ == 'open':
        p = skia.Path()
        p.moveTo(*P(L, W))
        p.lineTo(*P(0, 0))
        p.lineTo(*P(L, -W))
        c.drawPath(p, skia.Paint(AntiAlias=True, Color=col, Style=skia.Paint.kStroke_Style, StrokeWidth=lw,
                                 StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kMiter_Join))
        return 0.0
    if typ == 'diamond':
        h = L * 0.6
        poly([P(-h, 0), P(0, W * 0.8), P(h, 0), P(0, -W * 0.8)])
        return h * 0.9
    if typ == 'oval':
        rx, ry = L * 0.42, W * 0.84
        c.save()
        c.translate(tx, ty)
        c.rotate(math.degrees(ang))
        c.drawOval(skia.Rect.MakeLTRB(-rx, -ry, rx, ry), fill)
        c.restore()
        return rx * 0.9
    return 0.0


def draw_shapes(c, shapes, u):
    """도형 (사진 좌표). u = 출력 1 px에 해당하는 사진 px (선 두께는 출력 px 기준)"""
    for sh in shapes or []:
        lw = max(0.1, sh['w'] * u)
        col = color(sh['color'])
        ds = sh.get('ds') or 'solid'
        if sh['t'] == 'arrow':
            dx, dy = sh['x2'] - sh['x1'], sh['y2'] - sh['y1']
            ln = math.hypot(dx, dy)
            if ln < 0.01:
                continue
            ang = math.atan2(dy, dx)
            L = lw * HEADK.get(hz_l(sh.get('hz')), HEADK['m'])
            W = lw * HEADK.get(hz_w(sh.get('hz')), HEADK['m']) / 2
            be = arrow_head(c, sh.get('he') or 'none', sh['x2'], sh['y2'], ang, L, W, lw, col)
            bs = arrow_head(c, sh.get('hs') or 'none', sh['x1'], sh['y1'], ang + math.pi, L, W, lw, col)
            ux, uy = dx / ln, dy / ln
            heads = (sh.get('hs') not in (None, 'none')) or (sh.get('he') not in (None, 'none'))
            cap = skia.Paint.kRound_Cap if ds == 'dot' else (skia.Paint.kButt_Cap if heads or ds == 'dash' else skia.Paint.kRound_Cap)
            p = skia.Paint(AntiAlias=True, Color=col, Style=skia.Paint.kStroke_Style, StrokeWidth=lw, StrokeCap=cap)
            pe = _dash(ds, lw)
            if pe:
                p.setPathEffect(pe)
            a, b = min(bs, ln / 2), min(be, ln / 2)
            c.drawLine(sh['x1'] + ux * a, sh['y1'] + uy * a, sh['x2'] - ux * b, sh['y2'] - uy * b, p)
        else:
            x, y = min(sh['x1'], sh['x2']), min(sh['y1'], sh['y2'])
            w, h = abs(sh['x2'] - sh['x1']), abs(sh['y2'] - sh['y1'])
            p = skia.Paint(AntiAlias=True, Color=col, Style=skia.Paint.kStroke_Style, StrokeWidth=lw,
                           StrokeJoin=skia.Paint.kRound_Join if ds == 'dot' else skia.Paint.kMiter_Join,
                           StrokeCap=skia.Paint.kRound_Cap if ds == 'dot' else skia.Paint.kButt_Cap)
            pe = _dash(ds, lw)
            if pe:
                p.setPathEffect(pe)
            if sh['t'] == 'rect':
                c.drawRect(skia.Rect.MakeXYWH(x, y, w, h), p)
            else:
                c.drawOval(skia.Rect.MakeXYWH(x, y, max(0.02, w), max(0.02, h)), p)


def shape_handles(sh):
    if sh['t'] == 'arrow':
        return [('p1', sh['x1'], sh['y1']), ('p2', sh['x2'], sh['y2'])]
    L, R = min(sh['x1'], sh['x2']), max(sh['x1'], sh['x2'])
    T, B = min(sh['y1'], sh['y2']), max(sh['y1'], sh['y2'])
    return [('tl', L, T), ('tr', R, T), ('bl', L, B), ('br', R, B)]


def shape_bounds(sh, u):
    """도형이 그려지는 범위 (사진 좌표, 선 두께·머리 포함)"""
    lw = max(0.1, sh['w'] * u)
    pad = lw * (max(HEADK.values()) + 1) if sh['t'] == 'arrow' else lw
    return (min(sh['x1'], sh['x2']) - pad, min(sh['y1'], sh['y2']) - pad,
            max(sh['x1'], sh['x2']) + pad, max(sh['y1'], sh['y2']) + pad)


ACCENT = '#58c3d3'


def draw_shape_sel(c, sh, s):
    if not sh:
        return
    acc = color(ACCENT)
    if sh['t'] != 'arrow':
        x, y = min(sh['x1'], sh['x2']), min(sh['y1'], sh['y2'])
        p = skia.Paint(AntiAlias=True, Color=acc, Style=skia.Paint.kStroke_Style, StrokeWidth=1.2 / s,
                       PathEffect=skia.DashPathEffect.Make([5 / s, 4 / s], 0))
        c.drawRect(skia.Rect.MakeXYWH(x, y, abs(sh['x2'] - sh['x1']), abs(sh['y2'] - sh['y1'])), p)
    for _, x, y in shape_handles(sh):
        r = skia.Rect.MakeXYWH(x - 5 / s, y - 5 / s, 10 / s, 10 / s)
        c.drawRect(r, skia.Paint(Color=skia.ColorWHITE))
        c.drawRect(r, skia.Paint(AntiAlias=True, Color=acc, Style=skia.Paint.kStroke_Style, StrokeWidth=1.5 / s))


# ------------------------------------------------------------------ 레이아웃 라벨·바깥 글씨
def lay_label_text(i, style):
    t, i = '', i + 1
    while i > 0:
        k = (i - 1) % 26
        t = chr(97 + k) + t
        i = (i - 1) // 26
    if style == 'A':
        t = t.upper()
    return '(' + t + ')' if style == '(a)' else (t + ')' if style == 'a)' else t)


def label_geom(cell, i, L):
    """패널 라벨 위치·크기 (레이아웃 출력 px)"""
    fs = max(4.0, cell['w'] * (L.get('lsize') or 10) / 100)
    pad = fs * 0.35
    t = lay_label_text(i, L.get('lstyle', 'a'))
    tl, tw, ta, td, adv = measure(t, L.get('lfont') or 'Arial', fs, L.get('lbold'), False)
    pos = L.get('lpos', 'tl')
    if pos == 'tr':
        x = cell['x'] + cell['w'] - pad - adv       # 오른쪽 맞춤 (글자 진행 폭 기준)
    else:
        x = cell['x'] + pad
    if pos == 'bl':
        y = cell['y'] + cell['h'] - pad             # 기준선
    else:
        f = skia.Font(typeface(L.get('lfont') or 'Arial', L.get('lbold')), fs)
        y = cell['y'] + pad - f.getMetrics().fAscent   # 글자 상단(ascent)을 위쪽 여백에 맞춤
    return t, x, y, fs, (x - tl, y - ta, tw, ta + td)


def draw_lay_labels(c, G, L):
    if not L.get('label'):
        return
    for i, cell in enumerate(G['cells']):
        t, x, y, fs, _ = label_geom(cell, i, L)
        draw_text(c, t, x, y, L.get('lfont') or 'Arial', fs, L.get('lbold'), False, color(L.get('lcolor', '#ffffff')))


def draw_caps(c, G):
    for C in G['caps']:
        cc = C['c']
        draw_text(c, C['txt'], C['x'] + C['tl'], C['y'] + C['asc'], cc.get('font') or 'Arial', C['fs'],
                  cc.get('bold'), cc.get('ital'), color(cc.get('color') or '#000000'))
