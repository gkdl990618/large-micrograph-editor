"""픽셀 처리 (libvips): 자르기·회전·크기 변경·밝기/대비·저장
큰 사진도 필요한 부분만 읽어 처리하고, 스케일바·도형 같은 벡터 요소는 Skia로 그린 조각을 합성함
"""
import math

import numpy as np
import pyvips
import skia

from .util import clamp, js_round, is_gray_hex, hex_rgb
from .imgsrc import to_display, norm_color, DEEP, np_to_vips
from .model import nmpp
from . import geom, draw

MAXV = {'uchar': 255.0, 'char': 127.0, 'ushort': 65535.0, 'short': 32767.0}


def fill_values(img, fill):
    mx = MAXV.get(img.format, 1.0)
    alpha = 1 if img.hasalpha() else 0
    n = img.bands - alpha
    v = [mx] * n if fill == 'white' else [0.0] * n
    return v + [mx] * alpha


def extract_roi(img, cx, cy, w, h, ang, out_scale=1.0, fill='black', interp='bicubic'):
    """회전된 영역을 잘라 똑바로 편 영상 (좌표는 img 픽셀 기준, ang: 시계 방향 도)
    출력 크기는 round(w*out_scale) × round(h*out_scale). 사진 밖은 fill 색으로 채움"""
    bg = fill_values(img, fill)
    if abs(ang) < 1e-9:
        iw, ih = max(1, int(round(w))), max(1, int(round(h)))
        x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
        ix0, iy0 = max(0, x0), max(0, y0)
        ix1, iy1 = min(img.width, x0 + iw), min(img.height, y0 + ih)
        if ix1 <= ix0 or iy1 <= iy0:
            r = (pyvips.Image.black(iw, ih, bands=img.bands) + bg).cast(img.format).copy(interpretation=img.interpretation)
        else:
            r = img.crop(ix0, iy0, ix1 - ix0, iy1 - iy0)
            if (ix0, iy0, ix1, iy1) != (x0, y0, x0 + iw, y0 + ih):
                r = r.embed(ix0 - x0, iy0 - y0, iw, ih, extend='background', background=bg)
        if out_scale < 1:
            ow, oh = max(1, int(round(w * out_scale))), max(1, int(round(h * out_scale)))
            r = r.resize(ow / r.width, vscale=oh / r.height, kernel='lanczos3')
        return r
    th = math.radians(ang)
    co, si = math.cos(th), math.sin(th)
    hw, hh = w / 2, h / 2
    pts = [(cx + dx * co - dy * si, cy + dx * si + dy * co) for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]
    x0 = int(math.floor(min(p[0] for p in pts))) - 2
    x1 = int(math.ceil(max(p[0] for p in pts))) + 2
    y0 = int(math.floor(min(p[1] for p in pts))) - 2
    y1 = int(math.ceil(max(p[1] for p in pts))) + 2
    bw, bh = x1 - x0, y1 - y0
    ix0, iy0 = max(0, x0), max(0, y0)
    ix1, iy1 = min(img.width, x1), min(img.height, y1)
    S = out_scale
    ow, oh = max(1, int(round(w * S))), max(1, int(round(h * S)))
    if ix1 <= ix0 or iy1 <= iy0:
        return (pyvips.Image.black(ow, oh, bands=img.bands) + bg).cast(img.format).copy(interpretation=img.interpretation)
    reg = img.crop(ix0, iy0, ix1 - ix0, iy1 - iy0).embed(ix0 - x0, iy0 - y0, bw, bh, extend='background', background=bg)
    if S < 1:
        reg = reg.resize(S, kernel='lanczos3')
    ccx, ccy = (cx - x0) * S, (cy - y0) * S
    odx = ow / 2 - (co * ccx + si * ccy) - 0.5
    ody = oh / 2 - (-si * ccx + co * ccy) - 0.5
    return reg.affine([co, si, -si, co], oarea=[0, 0, ow, oh], odx=odx, ody=ody,
                      interpolate=pyvips.Interpolate.new(interp), background=bg)


def right_crop(img, r, fill):
    """90° 단위 회전: 픽셀을 그대로 옮김 (보간 없음)"""
    deg = int(round(r['deg'])) % 360
    sw, sh = (r['w'], r['h']) if deg in (0, 180) else (r['h'], r['w'])
    x0, y0 = int(round(r['cx'] - sw / 2)), int(round(r['cy'] - sh / 2))
    bg = fill_values(img, fill)
    ix0, iy0 = max(0, x0), max(0, y0)
    ix1, iy1 = min(img.width, x0 + sw), min(img.height, y0 + sh)
    reg = img.crop(ix0, iy0, max(1, ix1 - ix0), max(1, iy1 - iy0))
    if (ix0, iy0, ix1, iy1) != (x0, y0, x0 + sw, y0 + sh):
        reg = reg.embed(ix0 - x0, iy0 - y0, sw, sh, extend='background', background=bg)
    if deg == 90:
        reg = reg.rot270()
    elif deg == 180:
        reg = reg.rot180()
    elif deg == 270:
        reg = reg.rot90()
    return reg


def apply_adj(img, adj, src):
    """밝기·대비: 화면 표시 기준으로 v' = (v − 127.5)·2^(대비/50) + 127.5 + 밝기·1.28 (16-bit는 표시 범위로 환산)"""
    b, c = (adj or {}).get('b', 0), (adj or {}).get('c', 0)
    if not b and not c:
        return img
    f = 2.0 ** (c / 50.0)
    alpha = None
    if img.hasalpha():
        alpha = img[img.bands - 1]
        img = img.extract_band(0, n=img.bands - 1)
    fmt0 = img.format
    if fmt0 in DEEP:
        span = (src.hi - src.lo) if src else 65535.0
        lo = src.lo if src else 0.0
        c16 = lo + 127.5 * span / 255.0
        out = img.linear(f, c16 * (1 - f) + 1.28 * b * span / 255.0)
    else:
        out = img.linear(f, 127.5 * (1 - f) + 1.28 * b)
    out = out.rint().cast(fmt0).copy(interpretation=img.interpretation)
    if alpha is not None:
        out = out.bandjoin(alpha)
    return out


def out_from_img(o):
    """사진 좌표 → 출력 좌표 행렬 (Skia)"""
    r = o['r']
    m = skia.Matrix()
    if r['full'] and o['f'] == 1:
        return m
    m.preTranslate(o['W'] / 2, o['H'] / 2)
    m.preScale(o['fx'], o['fy'])
    m.preRotate(-r['deg'])
    m.preTranslate(-r['cx'], -r['cy'])
    return m


def make_base(it, o, S, adj=True, src_img=None):
    """출력 영상(오버레이 제외)의 libvips 파이프라인. 필요한 부분만 계산됨"""
    src = it.src
    img = src_img if src_img is not None else src.full
    if img.hasalpha():
        img = img.flatten(background=fill_values(img, S['opt']['fill'])[:-1] or [0])
    r, f = o['r'], o['f']
    fill = S['opt']['fill']
    W, H = o['W'], o['H']
    if r['full']:
        base = img
    elif r['right']:
        base = right_crop(img, r, fill)
    else:
        base = extract_roi(img, r['cx'], r['cy'], r['w'], r['h'], r['deg'], min(1.0, f), fill, 'bicubic')
    if base.width != W or base.height != H:
        if W < base.width and H < base.height:
            base = base.resize(W / base.width, vscale=H / base.height, kernel='lanczos3')
        elif S['exp']['interp'] == 'nearest':
            n = W / base.width
            if abs(n - round(n)) < 1e-9 and abs(H / base.height - round(n)) < 1e-9:
                base = base.zoom(int(round(n)), int(round(n)))
            else:
                base = base.resize(W / base.width, vscale=H / base.height, kernel='nearest')
        else:
            base = base.resize(W / base.width, vscale=H / base.height, kernel='cubic')
    if adj:
        base = apply_adj(base, it.adj, src)
    return base


# ------------------------------------------------------------------ 오버레이 (스케일바·도형·테두리)
def overlay_colors(it, g):
    cols = []
    B, T, BG = g['bar'], g['label'], g['bg']
    if B.get('show') is not False:
        cols += [B['color']]
        if B.get('outline'):
            cols.append(B['outlineColor'])
        if T['show']:
            cols.append(T['color'])
        if BG['on']:
            cols.append(BG['color'])
        if B.get('shOn'):
            cols.append(B['shColor'])
    if it.bd.get('on'):
        cols.append(it.bd['color'])
    cols += [sh['color'] for sh in it.shapes or []]
    return cols


def paint_overlays(c, it, o, g, S, bar=True):
    """출력 좌표계(캔버스 행렬이 출력 px→장치)에 도형·테두리·스케일바를 그림"""
    W, H = o['W'], o['H']
    k = geom.kfor(S, W, H)
    if it.shapes:
        c.save()
        c.concat(out_from_img(o))
        draw.draw_shapes(c, it.shapes, 1.0 / o['fx'])
        c.restore()
    if not o['r']['full'] or it.bd.get('on'):
        draw.draw_border(c, W, H, it.bd, k)
    gb = geom.layout_bar(W, H, o['q'], g, S) if bar else None
    if gb:
        draw.draw_bar(c, gb, g['bar'], g['label'], g['bg'], k)
    return gb


def overlay_rects(it, o, g, S):
    """오버레이가 그려지는 범위들 (출력 px)"""
    W, H = o['W'], o['H']
    k = geom.kfor(S, W, H)
    rects = []
    if it.bd.get('on') and it.bd.get('w', 0) > 0 and (not o['r']['full'] or True):
        t = max(1, int(round(it.bd['w'] * k))) + 2
        rects += [(0, 0, W, t), (0, H - t, W, H), (0, 0, t, H), (W - t, 0, W, H)]
    gb = geom.layout_bar(W, H, o['q'], g, S)
    if gb:
        rects.append(geom.bar_bounds(gb, g['bar'], k))
    if it.shapes:
        m = out_from_img(o)
        u = 1.0 / o['fx']
        for sh in it.shapes:
            x0, y0, x1, y1 = draw.shape_bounds(sh, u)
            pts = [m.mapXY(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            xs, ys = [p.x() for p in pts], [p.y() for p in pts]
            rects.append((min(xs), min(ys), max(xs), max(ys)))
    out = []
    for x0, y0, x1, y1 in rects:
        x0, y0 = max(0, int(math.floor(x0))), max(0, int(math.floor(y0)))
        x1, y1 = min(W, int(math.ceil(x1))), min(H, int(math.ceil(y1)))
        if x1 > x0 and y1 > y0:
            out.append((x0, y0, x1, y1))
    return out


def render_patches(paint, rects, W, H, tile=2048):
    """paint(canvas)로 그린 그림을 rects와 겹치는 타일만 잘라 (RGBA numpy, x, y) 목록으로 반환"""
    tiles = set()
    for x0, y0, x1, y1 in rects:
        for ty in range(y0 // tile, (y1 - 1) // tile + 1):
            for tx in range(x0 // tile, (x1 - 1) // tile + 1):
                tiles.add((tx, ty))
    out = []
    for tx, ty in sorted(tiles):
        x, y = tx * tile, ty * tile
        w, h = min(tile, W - x), min(tile, H - y)
        if w <= 0 or h <= 0:
            continue
        surf = draw.surface(w, h)
        c = surf.getCanvas()
        c.clear(skia.ColorTRANSPARENT)
        c.translate(-x, -y)
        paint(c)
        a = draw.snapshot_rgba(surf)
        al = a[:, :, 3]
        if not al.any():
            continue
        ys, xs = np.nonzero(al)
        ya, yb, xa, xb = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        out.append((a[ya:yb, xa:xb].copy(), x + int(xa), y + int(ya)))
    return out


def composite_patches(base, patches, gray_ok):
    """RGBA 조각들을 base 위에 합성 (16-bit·회색조 유지)"""
    if not patches:
        return base
    deep = base.format in DEEP
    nb = base.bands
    if nb in (1, 2) and not gray_ok:
        base = base.colourspace('rgb16' if deep else 'srgb') if base.interpretation in ('b-w', 'grey16') else base.bandjoin([base, base])
        nb = base.bands
    ovs, xs, ys = [], [], []
    for a, x, y in patches:
        v = np_to_vips(a)
        if nb == 1:
            v = v[0].bandjoin(v[3]).copy(interpretation='b-w')
        else:
            v = v.copy(interpretation='srgb')
        if deep:
            v = (v.cast('ushort') * 257).cast('ushort').copy(interpretation='grey16' if nb == 1 else 'rgb16')
        ovs.append(v)
        xs.append(int(x))
        ys.append(int(y))
    interp = base.interpretation
    out = base.composite(ovs, ['over'] * len(ovs), x=xs, y=ys, compositing_space=interp if interp in ('srgb', 'b-w', 'rgb16', 'grey16') else 'srgb')
    if out.bands > nb:
        out = out.extract_band(0, n=nb)
    if out.format != base.format:
        out = out.cast(base.format)
    return out.copy(interpretation=base.interpretation)


def compose_output(it, doc, force_w=None, progress_note=None):
    """저장할 최종 영상 (libvips 파이프라인)"""
    S = doc.S
    g = doc.G(it)
    o = geom.out_geom(it, g, S, force_w)
    base = make_base(it, o, S)
    base = norm_color(base) if base.interpretation not in ('srgb', 'b-w', 'rgb16', 'grey16', 'rgb', 'multiband') else base
    if base.bands > 3:
        base = base.extract_band(0, n=3)
    rects = overlay_rects(it, o, g, S)
    patches = render_patches(lambda c: paint_overlays(c, it, o, g, S), rects, o['W'], o['H']) if rects else []
    gray_ok = all(is_gray_hex(cc) for cc in overlay_colors(it, g))
    return composite_patches(base, patches, gray_ok), o


# ------------------------------------------------------------------ 저장
def save_image(img, path, S_exp, q_out=None, src=None, progress=None):
    fmt = S_exp['fmt']
    dpi = max(1, int(round(S_exp.get('dpi') or 300)))
    img = img.copy(xres=dpi / 25.4, yres=dpi / 25.4)
    if src is not None and src.icc and img.bands == src.bands and fmt != 'jpeg':
        img.set_type(pyvips.GValue.blob_type, 'icc-profile-data', src.icc)
    if progress:
        img.set_progress(True)
        img.signal_connect('eval', lambda im, p: progress(p.percent))
    if fmt == 'tiff':
        if q_out:
            img.set_type(pyvips.GValue.gstr_type, 'image-description',
                         'Large Micrograph Editor\nMPP = %.8g\nPixelSize = %.8g nm' % (q_out / 1000.0, q_out))
        comp = S_exp.get('tcomp') or 'none'
        kw = {'compression': comp, 'resunit': 'inch'}
        if comp in ('lzw', 'deflate') and img.format in ('uchar', 'ushort', 'char', 'short'):
            kw['predictor'] = 'horizontal'
        est = img.width * img.height * img.bands * (2 if img.format in DEEP else 1)
        if est > 3.5e9:
            kw['bigtiff'] = True
        img.tiffsave(path, **kw)
    elif fmt == 'png':
        img.pngsave(path, compression=6)
    else:
        if img.width > 65500 or img.height > 65500:
            raise ValueError('JPEG는 가로·세로 65,500 px까지만 저장할 수 있음')
        if img.format != 'uchar':
            lo, hi = (src.lo, src.hi) if src else (0, 65535)
            k = 255.0 / max(1e-9, hi - lo)
            img = img.linear(k, -lo * k).cast('uchar')
        if img.bands not in (1, 3):
            img = img.extract_band(0, n=3 if img.bands > 3 else 1)
        img.jpegsave(path, Q=int(round((S_exp.get('jpgQ') or 0.95) * 100)), optimize_coding=True)


# ------------------------------------------------------------------ 화면용 영역 렌더링 (백그라운드)
def rgba_np(img):
    """화면 표시용 8-bit RGB → RGBA numpy"""
    img = img.bandjoin(255)
    return np.ndarray(buffer=img.write_to_memory(), dtype=np.uint8, shape=(img.height, img.width, 4))


def view_region(src, ix0, iy0, iw, ih, outw, outh):
    """편집 화면: 원본(또는 피라미드 단계)에서 보이는 영역만 읽어 화면 해상도로"""
    zx = outw / iw
    img, f = src.level(zx)
    x0, y0 = int(math.floor(ix0 / f)), int(math.floor(iy0 / f))
    x1 = min(img.width, int(math.ceil((ix0 + iw) / f)))
    y1 = min(img.height, int(math.ceil((iy0 + ih) / f)))
    x0, y0 = clamp(x0, 0, img.width - 1), clamp(y0, 0, img.height - 1)
    r = img.crop(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
    sx, sy = outw / r.width, outh / r.height
    r = r.resize(sx, vscale=sy, kernel='nearest' if sx >= 1 else 'lanczos3')
    return rgba_np(to_display(r, src.lo, src.hi)), (x0 * f, y0 * f, r.width / sx * f, r.height / sy * f)


def result_region(it, doc, o, wx0, wy0, ww, wh, s):
    """결과 화면: 출력 좌표 (wx0,wy0,ww,wh) 영역을 배율 s(화면 px / 출력 px)로 (밝기·대비·오버레이 제외)"""
    S = doc.S
    src = it.src
    ow, oh = max(1, int(round(ww * s))), max(1, int(round(wh * s)))
    if s >= 1:
        base = make_base(it, o, S, adj=False)
        x0, y0 = int(clamp(math.floor(wx0), 0, o['W'] - 1)), int(clamp(math.floor(wy0), 0, o['H'] - 1))
        x1, y1 = int(clamp(math.ceil(wx0 + ww), x0 + 1, o['W'])), int(clamp(math.ceil(wy0 + wh), y0 + 1, o['H']))
        r = base.crop(x0, y0, x1 - x0, y1 - y0)
        r = r.resize(s, kernel='nearest')
        return rgba_np(to_display(r, src.lo, src.hi)), (x0, y0, (x1 - x0), (y1 - y0))
    r_ = o['r']
    a = r_['a']
    u, v = wx0 + ww / 2, wy0 + wh / 2
    lx, ly = (u - o['W'] / 2) / o['fx'], (v - o['H'] / 2) / o['fy']
    cx = r_['cx'] + lx * math.cos(a) - ly * math.sin(a)
    cy = r_['cy'] + lx * math.sin(a) + ly * math.cos(a)
    sc = s * o['fx']                       # 화면 px / 사진 px
    img, lf = src.level(sc)
    deg = r_['deg'] if not r_['full'] else 0.0
    reg = extract_roi(img, cx / lf, cy / lf, ww / o['fx'] / lf, wh / o['fy'] / lf, deg, min(1.0, sc * lf),
                      S['opt']['fill'], 'bicubic')
    if reg.hasalpha():
        reg = reg.flatten()
    if reg.width != ow or reg.height != oh:
        reg = reg.resize(ow / reg.width, vscale=oh / reg.height, kernel='lanczos3' if sc * lf < 1 else 'linear')
    return rgba_np(to_display(reg, src.lo, src.hi)), (wx0, wy0, ww, wh)


def lut_filter(adj):
    """화면 미리보기용 밝기·대비 (Skia 색 행렬)"""
    b, c = (adj or {}).get('b', 0), (adj or {}).get('c', 0)
    if not b and not c:
        return None
    f = 2.0 ** (c / 50.0)
    off = (127.5 * (1 - f) + 1.28 * b) / 255.0
    return skia.ColorFilters.Matrix([f, 0, 0, 0, off, 0, f, 0, 0, off, 0, 0, f, 0, off, 0, 0, 0, 1, 0])


def output_preview(it, doc, maxw, maxh, hq=True, sb=True, force_w=None):
    """출력 전체를 maxw×maxh 안에 맞춘 미리보기 (밝기·대비·오버레이 포함) → RGBA numpy"""
    S = doc.S
    g = doc.G(it)
    o = geom.out_geom(it, g, S, force_w)
    s = min(maxw / o['W'], maxh / o['H'])
    pw, ph = max(1, int(round(o['W'] * s))), max(1, int(round(o['H'] * s)))
    surf = draw.surface(pw, ph)
    c = surf.getCanvas()
    c.clear(skia.ColorBLACK if S['opt']['fill'] != 'white' else skia.ColorWHITE)
    paint = skia.Paint(AntiAlias=True)
    cf = lut_filter(it.adj)
    if cf:
        paint.setColorFilter(cf)
    if hq:
        a, (wx, wy, ww, wh) = result_region(it, doc, o, 0, 0, o['W'], o['H'], s)
        im = draw.image_from_rgba(a)
        c.save()
        c.scale(s, s)
        c.drawImageRect(im, skia.Rect.MakeXYWH(wx, wy, ww, wh),
                        skia.SamplingOptions(skia.FilterMode.kLinear) if s < 1 else skia.SamplingOptions(), paint)
        c.restore()
    else:
        im = draw.image_from_rgba(rgba_np(it.src.proxy))
        k = it.src.proxy_k
        c.save()
        c.scale(s, s)
        c.clipRect(skia.Rect.MakeWH(o['W'], o['H']))
        c.concat(out_from_img(o))
        c.scale(1 / k, 1 / k)
        c.drawImage(im, 0, 0, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), paint)
        c.restore()
    c.save()
    c.scale(s, s)
    paint_overlays(c, it, o, g, S, bar=sb)
    c.restore()
    return draw.snapshot_rgba(surf), o


# ------------------------------------------------------------------ 레이아웃 저장
def compose_layout(doc, G, progress=None):
    """레이아웃 한 장 (8-bit RGB). 각 칸은 그 사진의 출력(스케일바 포함)을 칸 가로에 맞춰 새로 그림"""
    S = doc.S
    L = S['lay']
    W, H = G['W'], G['H']
    bg = list(hex_rgb(L['bg']))
    canvas = (pyvips.Image.black(W, H, bands=3) + bg).cast('uchar').copy(interpretation='srgb')
    for cell in G['cells']:
        it = cell['it']
        img, o = compose_output(it, doc, force_w=cell['w'])
        img = to_display(img, it.src.lo, it.src.hi)
        if img.width != cell['w'] or img.height != cell['h']:
            img = img.resize(cell['w'] / img.width, vscale=cell['h'] / img.height)
        canvas = canvas.insert(img, int(cell['x']), int(cell['y']))
    rects = []
    if L.get('label'):
        for i, cell in enumerate(G['cells']):
            _, _, _, fs, (bx, by, bw, bh) = draw.label_geom(cell, i, L)
            rects.append((int(bx - 4), int(by - 4), int(bx + bw + 6), int(by + bh + 6)))
    for C in G['caps']:
        rects.append((int(C['x'] - 4), int(C['y'] - 4), int(C['x'] + C['w'] + 6), int(C['y'] + C['h'] + 6)))
    rects = [(max(0, a), max(0, b), min(W, c), min(H, d)) for a, b, c, d in rects if c > 0 and d > 0]

    def paint(c):
        draw.draw_lay_labels(c, G, L)
        draw.draw_caps(c, G)
    patches = render_patches(paint, rects, W, H) if rects else []
    return composite_patches(canvas, patches, False)
