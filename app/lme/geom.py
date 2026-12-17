"""자르기·출력 크기·스케일바 배치 계산 (현미경 사진 편집기와 같은 계산식)"""
import math

from .util import clamp, fmt, norm_deg, js_round
from .model import nmpp
from . import draw


def crop_rect(it, g, write_back=True):
    """사진 좌표의 자르기 영역. g: 사진의 그룹 설정"""
    if not it:
        return None
    q = nmpp(it)
    C = g['crop']
    if not C['on'] or not q:
        return {'x': 0, 'y': 0, 'w': it.w, 'h': it.h, 'cx': it.w / 2, 'cy': it.h / 2, 'a': 0.0, 'deg': 0.0,
                'right': True, 'full': True, 'out': False, 'clipped': False}
    if C['square']:
        C['hNm'] = C['wNm']
    w = int(clamp(js_round(C['wNm'] / q), 1, it.w))
    h = int(clamp(js_round(C['hNm'] / q), 1, it.h))
    deg = norm_deg(it.r['deg'])
    a = math.radians(deg)
    right = abs(deg % 90) < 1e-9
    co, si = abs(math.cos(a)), abs(math.sin(a))
    if right:
        co, si = round(co), round(si)
    ex, ey = (w * co + h * si) / 2, (w * si + h * co) / 2
    out = ex * 2 > it.w + 0.01 or ey * 2 > it.h + 0.01
    cx = it.w / 2 if ex * 2 > it.w else clamp(it.pos['x'], ex, it.w - ex)
    cy = it.h / 2 if ey * 2 > it.h else clamp(it.pos['y'], ey, it.h - ey)
    if right:
        cx = js_round(cx - ex) + ex
        cy = js_round(cy - ey) + ey
    if write_back:
        it.pos['x'], it.pos['y'] = cx, cy
    return {'cx': cx, 'cy': cy, 'w': w, 'h': h, 'a': a, 'deg': deg, 'right': right, 'out': out, 'full': False,
            'x': js_round(cx - w / 2), 'y': js_round(cy - h / 2),
            'clipped': w < js_round(C['wNm'] / q) or h < js_round(C['hNm'] / q)}


def corners(r):
    c, s = math.cos(r['a']), math.sin(r['a'])
    out = []
    for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        x, y = u * r['w'] / 2, v * r['h'] / 2
        out.append((r['cx'] + x * c - y * s, r['cy'] + x * s + y * c))
    return out


def to_local(px, py, r):
    """사진 좌표 → 자르기 영역 기준 좌표 (왼쪽 위 0,0)"""
    dx, dy = px - r['cx'], py - r['cy']
    c, s = math.cos(r['a']), math.sin(r['a'])
    return dx * c + dy * s + r['w'] / 2, -dx * s + dy * c + r['h'] / 2


def from_local(lx, ly, r):
    c, s = math.cos(r['a']), math.sin(r['a'])
    x, y = lx - r['w'] / 2, ly - r['h'] / 2
    return r['cx'] + x * c - y * s, r['cy'] + x * s + y * c


def kfor(S, W, H):
    return min(W, H) / 1000.0 if S['opt']['prop'] else 1.0


def out_geom(it, g, S, force_w=None):
    """출력 크기. force_w: 레이아웃 칸 가로에 맞춰 출력"""
    r = crop_rect(it, g)
    if not r:
        return None
    q = nmpp(it)
    t = S['exp']['target']
    f = t / max(r['w'], r['h']) if t else 1.0
    if t and S['exp']['snap']:
        f = max(1, js_round(f))
    if force_w and force_w != max(1, js_round(r['w'] * f)):
        f = force_w / r['w']
    W, H = max(1, js_round(r['w'] * f)), max(1, js_round(r['h'] * f))
    return {'r': r, 'W': int(W), 'H': int(H), 'f': f, 'fx': W / r['w'], 'fy': H / r['h'],
            'q': q * r['w'] / W if q else None}


def bar_px(B, q):
    return max(1, js_round(B['nm'] / q)) if q else 0


def label_text(B, T):
    """스케일바 글씨: 단위 nm / µm / mm / 없음. 직접 쓴 글씨에도 단위를 붙임 (이미 단위가 있으면 그대로)"""
    u = T['unit']
    us = {'um': ' µm', 'mm': ' mm', 'none': ''}.get(u, ' nm')
    t = (T.get('text') or '').strip()
    import re
    if t:
        return t if (not us or re.search(r'(nm|µm|μm|um|mm)\s*$', t, re.I)) else t + us
    if u == 'um':
        return fmt(B['nm'] / 1000, 3) + ' µm'
    if u == 'mm':
        return fmt(B['nm'] / 1e6, 4) + ' mm'
    return fmt(B['nm'], 2) + us


def layout_bar(W, H, q, g, S):
    """스케일바 배치 (출력 px 좌표)"""
    B, T = g['bar'], g['label']
    if B.get('show') is False:
        return None
    L = bar_px(B, q)
    if not L:
        return None
    line = B.get('line', True) is not False      # False: 숫자만 (막대 없이 글씨만)
    if not line and not T['show']:
        return None
    k = kfor(S, W, H)
    z = lambda v: js_round(v * k)
    t = max(1, z(B['thick']))
    bh = t if B['style'] == 'bar' else max(t, z(B['tick']))
    lineY = js_round((bh - t) / 2) if B['style'] == 'ticks' else (bh - t if B['style'] == 'bracket' else 0)
    fs = max(4, z(T['size']))
    tw = ta = td = 0
    tl = 0
    txt = ''
    if T['show']:
        txt = label_text(B, T)
        tl, tw, ta, td, _ = draw.measure(txt, T['font'], fs, T['bold'], False)
    th = ta + td
    gp = z(T['gap']) if T['show'] else 0
    tx = ty = 0
    if not T['show']:
        iw, ih, bx, by = L, bh, 0, 0
    elif not line:
        iw, ih, bx, by = tw, th, 0, 0
    elif T['pos'] in ('above', 'below'):
        iw, ih = max(L, tw), bh + gp + th
        bx, tx = js_round((iw - L) / 2), js_round((iw - tw) / 2)
        if T['pos'] == 'above':
            ty, by = 0, th + gp
        else:
            by, ty = 0, bh + gp
    else:
        iw, ih = L + gp + tw, max(bh, th)
        by, ty = js_round((ih - bh) / 2), js_round((ih - th) / 2)
        if T['pos'] == 'left':
            tx, bx = 0, tw + gp
        else:
            bx, tx = 0, L + gp
    o = max(0, z(B['outline']))
    pad = (z(g['bg']['pad']) if g['bg']['on'] else 0) + o
    gw, gh = iw + pad * 2, ih + pad * 2
    fx, fy = max(0, W - gw), max(0, H - gh)
    if B['anchor'] == 'custom':
        gx, gy = B['cx'] * fx, B['cy'] * fy
    else:
        gx = z(B['mx']) if B['anchor'][1] == 'l' else W - z(B['mx']) - gw
        gy = z(B['my']) if B['anchor'][0] == 't' else H - z(B['my']) - gh
    gx, gy = js_round(clamp(gx, 0, fx)), js_round(clamp(gy, 0, fy))
    return {'L': L, 't': t, 'bh': bh, 'lineY': lineY, 'txt': txt, 'tl': tl, 'ta': ta, 'fs': fs, 'gx': gx, 'gy': gy,
            'gw': gw, 'gh': gh, 'fx': fx, 'fy': fy, 'o': o, 'bx': gx + pad + bx, 'by': gy + pad + by,
            'tx': gx + pad + tx, 'ty': gy + pad + ty, 'over': gw > W or gh > H, 'k': k, 'line': line}


def bar_bounds(gb, B, k):
    """스케일바 그림 범위 (그림자 포함, 출력 px)"""
    x0, y0, x1, y1 = gb['gx'], gb['gy'], gb['gx'] + gb['gw'], gb['gy'] + gb['gh']
    m = gb['fs'] * 0.5 + 4
    if B.get('shOn'):
        m += abs(B['shDx'] * k) + abs(B['shDy'] * k) + B['shBlur'] * k * 2
    return x0 - m, y0 - m, x1 + m, y1 + m


# ------------------------------------------------------------------ 레이아웃
def cap_geom(c, cw, i):
    txt = (c.get('text') or '').strip()
    if not txt:
        return None
    fs = max(4, js_round(cw * (c.get('size') or 4) / 100))
    tl, w, asc, desc, _ = draw.measure(txt, c.get('font') or 'Arial', fs, c.get('bold'), c.get('ital'))
    desc = max(desc, int(math.ceil(fs * 0.2))) if desc == 0 else desc
    return {'i': i, 'c': c, 'txt': txt, 'fs': fs, 'tl': tl, 'asc': asc, 'w': w, 'h': asc + desc, 'p': c.get('pos') or 'br',
            'gap': max(0, js_round(c.get('gap') or 0)), 'dx': c.get('dx'), 'dy': c.get('dy'), 'rx': 0, 'ry': 0, 'x': 0, 'y': 0}


def lay_geom(lst, doc):
    """레이아웃 배치 (출력 px). lst: 레이아웃에 들어가는 사진 목록"""
    S = doc.S
    L = S['lay']
    n = len(lst)
    if not n:
        return None
    cols = int(clamp(js_round(L['cols']) or 1, 1, n))
    rows = int(math.ceil(n / cols))
    os_ = [out_geom(it, doc.G(it), S) for it in lst]
    nat = max(o['W'] for o in os_)
    gx = max(0, js_round(L['gapX']) or 0)
    gy = max(0, js_round(L['gapY']) or 0)
    cw = nat
    hs = [out_geom(it, doc.G(it), S, cw)['H'] for it in lst]
    ch = max(hs)
    gW, gH = cols * cw + (cols - 1) * gx, rows * ch + (rows - 1) * gy
    caps = [x for x in (cap_geom(c, cw, k) for k, c in enumerate(L.get('caps') or [])) if x]
    for side in ('t', 'b'):
        cs = [C for C in caps if C['p'] != 'xy' and C['p'][0] == side]
        if not cs:
            continue
        rowsC = []
        for C in cs:
            al = C['p'][1]
            r = next((r for r in rowsC if al not in r), None)
            if r is None:
                r = {}
                rowsC.append(r)
            r[al] = C
        sp = js_round(max(C['fs'] for C in cs) * 0.35)
        off = max(C['gap'] for C in cs)
        for r in rowsC:
            h = max(C['h'] for C in r.values())
            wl = r['l']['w'] if 'l' in r else 0
            wc = r['c']['w'] if 'c' in r else 0
            wr = r['r']['w'] if 'r' in r else 0
            lX, cX, rX = 0, js_round((gW - wc) / 2), gW - wr
            if 'l' in r and 'c' in r:
                cX = max(cX, wl + sp)
            if 'c' in r and 'r' in r:
                rX = max(rX, cX + wc + sp)
            if 'l' in r and 'r' in r and 'c' not in r:
                rX = max(rX, wl + sp)
            y = gH + off if side == 'b' else -(off + h)
            for al, X in (('l', lX), ('c', cX), ('r', rX)):
                if al in r:
                    r[al]['rx'] = X
                    r[al]['ry'] = y + h - r[al]['h']
            off += h + sp
    for C in caps:
        if C['p'] == 'xy':
            C['rx'] = js_round(gW - C['w'] if C['dx'] is None else C['dx'] * cw)
            C['ry'] = js_round(gH + C['gap'] if C['dy'] is None else C['dy'] * cw)
    x0 = min([0] + [C['rx'] for C in caps])
    y0 = min([0] + [C['ry'] for C in caps])
    x1 = max([gW] + [C['rx'] + C['w'] for C in caps])
    y1 = max([gH] + [C['ry'] + C['h'] for C in caps])
    ox, oy = -x0, -y0
    W, H = x1 - x0, y1 - y0
    for C in caps:
        C['x'], C['y'] = C['rx'] + ox, C['ry'] + oy
    cells = []
    for i, it in enumerate(lst):
        c, r = i % cols, i // cols
        cells.append({'x': ox + c * (cw + gx), 'y': oy + r * (ch + gy) + (ch - hs[i]) // 2, 'w': cw, 'h': hs[i], 'it': it})
    return {'cols': cols, 'rows': rows, 'cw': cw, 'ch': ch, 'gx': gx, 'gy': gy, 'nat': nat, 'gW': gW, 'gH': gH,
            'ox': ox, 'oy': oy, 'caps': caps, 'W': int(W), 'H': int(H), 'cells': cells,
            'same': all(o['W'] == nat for o in os_), 'fs': [cw / o['W'] for o in os_]}
