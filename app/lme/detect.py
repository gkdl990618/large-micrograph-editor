"""스케일바 자동 감지 (현미경 사진 편집기의 감지 방식을 numpy로 옮김)
- 막대형: 밝거나 어두운 가로 막대 (순백·순흑부터 찾고 회색 막대까지 넓힘)
- 눈금자형: 같은 간격의 얇은 눈금 (Hitachi TEM 등)
큰 사진은 분석 영상(긴 변 6000 px 이하)에서 찾은 뒤 원본 해상도에서 끝점을 다시 다듬음
"""
import math

import numpy as np

from .util import fmt, nice_num
from .imgsrc import META_LABEL
from .model import msg_add, msg_set

THR = [(200, 55), (150, 100), (110, 140)]


def _runs(rows_bool):
    """2D 불리언 배열의 가로 연속 구간: (행, 시작, 끝) 배열"""
    a = rows_bool.astype(np.int8)
    p = np.zeros((a.shape[0], a.shape[1] + 2), np.int8)
    p[:, 1:-1] = a
    d = np.diff(p, axis=1)
    sy, sx = np.nonzero(d == 1)
    ey, ex = np.nonzero(d == -1)
    return sy, sx, ex - 1


def _med(gray, y, x0, x1):
    h = gray.shape[0]
    if y < 0 or y >= h:
        return None
    a = np.sort(gray[y, x0:x1 + 1])
    return int(a[len(a) >> 1]) if len(a) else None


def detect_gray(gray, y_start_frac=0.6):
    """반환: dict(kind='ruler'|'bar', ...) 또는 None"""
    h, w = gray.shape
    state = {'best': None}

    def contrast_ok(g, bright):
        inner = sorted(v for v in (_med(gray, y, g['x0'], g['x1']) for y in range(g['y0'], g['y1'] + 1)) if v is not None)
        if not inner:
            return False
        m = inner[len(inner) >> 1]

        def side(ys):
            v = [x for x in (_med(gray, y, g['x0'], g['x1']) for y in ys) if x is not None]
            return sum(v) / len(v) if v else None
        fa, fb = side([g['y0'] - 3, g['y0'] - 2]), side([g['y1'] + 2, g['y1'] + 3])
        if fa is None and fb is None:
            return False
        ok = lambda f: f is None or ((m - f) if bright else (f - m)) >= 50
        return ok(fa) and ok(fb)

    def refine(row, bright):
        x0, x1, y = row
        r = gray[y]
        inner = np.sort(r[x0 + 1:x1])
        m = int(inner[len(inner) >> 1]) if len(inner) else int(r[x0])
        outs = [int(r[x0 - k]) for k in range(3, 9) if x0 - k >= 0] + [int(r[x1 + k]) for k in range(3, 9) if x1 + k < w]
        if not outs:
            return x0, x1
        outs.sort()
        mid = (m + outs[len(outs) >> 1]) / 2
        ok = (lambda v: v >= mid) if bright else (lambda v: v <= mid)
        a, b = x0, x1
        while a > 0 and ok(r[a - 1]):
            a -= 1
        while a < b and not ok(r[a]):
            a += 1
        while b < w - 1 and ok(r[b + 1]):
            b += 1
        while b > a and not ok(r[b]):
            b -= 1
        return a, b

    def scan_level(y0, tb, td):
        sub = gray[y0:]
        for bright in (True, False):
            hitm = sub >= tb if bright else sub <= td
            sy, sx, ex = _runs(hitm)
            ln = ex - sx + 1
            sel = (sx > 0) & (ex < w - 1) & (ln >= w * 0.025) & (ln <= w * 0.85)
            sy, sx, ex = sy[sel] + y0, sx[sel], ex[sel]
            groups, prev, prev_y = [], [], None
            cur, cur_y = [], None
            for y, x, e in zip(sy.tolist(), sx.tolist(), ex.tolist()):
                if y != cur_y:
                    if cur_y is not None:
                        prev, prev_y = cur, cur_y
                    if prev_y is not None and prev_y != y - 1:
                        prev = []
                    cur, cur_y = [], y
                g = next((p for p in prev if abs(p['x0'] - x) <= 2 and abs(p['x1'] - e) <= 2), None)
                if g:
                    g['rows'].append((x, e, y))
                    g['x0'], g['x1'], g['y1'] = x, e, y
                else:
                    g = {'x0': x, 'x1': e, 'y0': y, 'y1': y, 'rows': [(x, e, y)], 'bright': bright}
                    groups.append(g)
                cur.append(g)
            for g in groups:
                n = len(g['rows'])
                if n < 2 or n > max(4, h * 0.05):
                    continue

                def edge(y):
                    if y < 0 or y >= h:
                        return 0.0
                    seg = gray[y, g['x0']:g['x1'] + 1]
                    hh = (seg >= tb) if bright else (seg <= td)
                    return float(hh.mean()) if len(seg) else 0.0
                if edge(g['y0'] - 1) > 0.5 or edge(g['y1'] + 1) > 0.5:
                    continue
                if not contrast_ok(g, bright):
                    continue
                lens = sorted(r[1] - r[0] + 1 for r in g['rows'])
                len0 = lens[n >> 1]
                row = next(r for r in g['rows'] if r[1] - r[0] + 1 == len0)
                a, b = refine(row, bright)
                L = b - a + 1
                score = L * min(1, L / n / 20)
                best = state['best']
                if not best or score > best['score']:
                    state['best'] = {'len': L, 'score': score, 'x0': a, 'x1': b, 'y': row[2], 'thick': n,
                                     'bright': bright, 'y0': g['y0'], 'y1': g['y1']}

    def try_region(y0):
        for tb, td in THR:
            scan_level(y0, tb, td)
            if state['best']:
                break

    def find_ruler(y0):
        res = None
        maxW = max(8, w * 0.006)
        sub = gray[y0:]
        for bright in (True, False):
            hitm = sub >= 200 if bright else sub <= 55
            sy, sx, ex = _runs(hitm)
            ln = ex - sx + 1
            sel = (sx > 0) & (ex < w - 1) & (ln <= maxW)
            sy, sx, ex = sy[sel] + y0, sx[sel], ex[sel]
            if not len(sy):
                continue
            seen = {}
            bounds = np.flatnonzero(np.diff(sy)) + 1
            starts = np.concatenate(([0], bounds))
            ends = np.concatenate((bounds, [len(sy)]))
            for a0, a1 in zip(starts.tolist(), ends.tolist()):
                if a1 - a0 < 5 or a1 - a0 > 3000:
                    continue
                y = int(sy[a0])
                marks = list(zip(sx[a0:a1].tolist(), ex[a0:a1].tolist()))
                cen = [(m[0] + m[1] + 1) / 2 for m in marks]
                nm_ = len(marks)
                s = 0
                for i in range(1, nm_ + 1):
                    d = cen[i] - cen[i - 1] if i < nm_ else -1
                    d0 = cen[s + 1] - cen[s] if i - s > 1 else d
                    if i < nm_ and d >= 4 and abs(d - d0) <= max(1.5, d0 * 0.05):
                        continue
                    n = i - s
                    if n >= 5:
                        c0, c1 = cen[s], cen[i - 1]
                        ws = sorted(marks[k][1] - marks[k][0] + 1 for k in range(s, i))
                        mw = ws[len(ws) >> 1]
                        if c1 - c0 >= w * 0.08 and d0 >= 4 * mw and ws[-1] - ws[0] <= max(1, mw * 0.3):
                            key = (c0, c1, n)
                            g = seen.get(key) or {'n': n, 'c0': c0, 'c1': c1, 'x0': marks[s][0], 'x1': marks[i - 1][1],
                                                  'rows': 0, 'y0': y, 'bright': bright}
                            g['rows'] += 1
                            g['y1'] = y
                            seen[key] = g
                    s = i - 1 if i < nm_ else i
            for g in seen.values():
                if g['rows'] >= 3 and (not res or g['rows'] * (g['c1'] - g['c0']) > res['rows'] * (res['c1'] - res['c0'])):
                    res = g
        return res

    y6 = int(math.floor(h * y_start_frac))
    ruler = find_ruler(y6)
    if not ruler:
        try_region(y6)
        if not state['best']:
            ruler = find_ruler(0)
        if not state['best'] and not ruler:
            try_region(0)
    if ruler:
        return dict(kind='ruler', **ruler)
    if state['best']:
        return dict(kind='bar', **state['best'])
    return None


def refine_full(src, res, s):
    """분석 영상(배율 s)에서 찾은 막대를 원본 해상도에서 다시 다듬음"""
    if s >= 1 or res['kind'] != 'bar':
        return res
    inv = 1.0 / s
    yc = (res['y0'] + res['y1'] + 1) / 2 * inv
    x0, x1 = res['x0'] * inv, (res['x1'] + 1) * inv
    m = (x1 - x0) * 0.05 + 2 * inv + 12
    rx0, rx1 = int(max(0, x0 - m)), int(min(src.w, x1 + m))
    ry = int(yc)
    g = src.gray_region(rx0, ry, rx1 - rx0, 1)
    if g is None:
        return res
    row = g[0]
    bright = res['bright']
    a = int(round(x0 - rx0))
    b = int(round(x1 - rx0)) - 1
    a, b = max(0, min(len(row) - 1, a)), max(0, min(len(row) - 1, b))
    inner = np.sort(row[a + 1:b]) if b > a + 1 else row[a:b + 1]
    mval = int(inner[len(inner) >> 1])
    outs = sorted(int(v) for v in list(row[:max(1, a - 2)][-8:]) + list(row[b + 3:][:8]))
    if not outs:
        return res
    mid = (mval + outs[len(outs) >> 1]) / 2
    ok = (lambda v: v >= mid) if bright else (lambda v: v <= mid)
    w = len(row)
    while a > 0 and ok(row[a - 1]):
        a -= 1
    while a < b and not ok(row[a]):
        a += 1
    while b < w - 1 and ok(row[b + 1]):
        b += 1
    while b > a and not ok(row[b]):
        b -= 1
    out = dict(res)
    out.update(x0=a + rx0, x1=b + rx0, len=b - a + 1, y=ry, y0=int(res['y0'] * inv), y1=int((res['y1'] + 1) * inv) - 1)
    out['thick'] = out['y1'] - out['y0'] + 1
    return out


def apply_detect(it, res, s):
    """감지 결과를 사진에 적용 (좌표는 원본 px)"""
    it.msgWarn = False
    it.ruler = None
    it.barBox = None
    inv = 1.0 / s if s < 1 else 1.0
    if res and res['kind'] == 'ruler':
        x0, x1, c0, c1 = res['x0'] * inv, (res['x1'] + 1) * inv, res['c0'] * inv, res['c1'] * inv
        outer = x1 - x0
        ln = c1 - c0
        y = round((res['y0'] + res['y1']) / 2 * inv) + 0.5
        it.ruler = {'n': res['n'], 'outer': outer, 'center': ln, 'Mo': {'x1': x0, 'y1': y, 'x2': x1, 'y2': y},
                    'Mc': {'x1': c0, 'y1': y, 'x2': c1, 'y2': y}, 'mode': 'outer'}
        it.cal['px'] = outer
        it.M = dict(it.ruler['Mo'])
        it.barBox = {'x0': x0, 'x1': x1 - 1, 'y0': res['y0'] * inv, 'y1': res['y1'] * inv}
        msg_set(it, '눈금자형 감지: 눈금 %d개 · 양 끝 눈금의 바깥쪽 끝~끝 %s px를 사용함 (눈금 중심~중심 %s px). 확대해서 끝점 확인 필요.',
                res['n'], fmt(outer, 1), fmt(ln, 1))
    elif res and res['kind'] == 'bar':
        it.cal['px'] = float(res['len'])
        it.M = {'x1': res['x0'], 'y1': res['y'] + 0.5, 'x2': res['x1'] + 1, 'y2': res['y'] + 0.5}
        it.barBox = {'x0': res['x0'], 'x1': res['x1'], 'y0': res['y0'], 'y1': res['y1']}
        msg_set(it, '막대 감지: %d px (x %d–%d, 두께 %d px, 밝은색). 확대해서 끝점 확인 필요.' if res['bright'] else
                '막대 감지: %d px (x %d–%d, 두께 %d px, 어두운색). 확대해서 끝점 확인 필요.', res['len'], res['x0'], res['x1'], res['thick'])
    else:
        msg_set(it, '자동 감지 실패. “드래그로 직접 측정”으로 스케일 양끝 지정 필요.')
        it.msgWarn = True
        return False
    return True


def set_cal_value(it, nm):
    """표준값(nm)을 보기 좋은 단위로 기존 스케일 값 칸에 입력"""
    if nm >= 1e6:
        it.cal['nm'], it.cal['unit'] = float('%.6g' % (nm / 1e6)), 'mm'
    elif nm >= 1000:
        it.cal['nm'], it.cal['unit'] = float('%.6g' % (nm / 1000)), 'um'
    else:
        it.cal['nm'], it.cal['unit'] = float('%.6g' % nm), 'nm'


def apply_meta(it, meta):
    """메타데이터 배율(nm/px)을 감지한 스케일바 길이와 비교해 스케일 값을 자동 입력"""
    if not meta:
        return
    it.meta = meta
    p = meta['pixelNm']
    lab = META_LABEL.get(meta.get('src'), '메타데이터')
    if it.cal['px'] > 0 and it.M:
        extra = ''
        if it.ruler:
            def dv(px):
                v = px * p
                n = nice_num(v)
                return abs(v - n) / n
            if dv(it.ruler['center']) + 0.002 < dv(it.ruler['outer']):
                it.ruler['mode'] = 'center'
                it.cal['px'] = it.ruler['center']
                it.M = dict(it.ruler['Mc'])
                extra = fmt(it.ruler['center'], 1)
        val = it.cal['px'] * p
        nice = nice_num(val)
        dev = abs(val - nice) / nice
        if dev < 0.03:
            set_cal_value(it, nice)
            it.ok = True
            if extra:
                msg_add(it, ' 눈금 중심~중심 %s px 쪽이 메타데이터와 더 잘 맞아 그 값을 사용함.', extra)
            msg_add(it, ' %s의 픽셀 크기 %s nm와 일치해서 스케일 값 %s nm를 자동 입력함.', lab, fmt(p, 4), fmt(nice, 3))
        else:
            it.msgWarn = True
            if extra:
                msg_add(it, ' 눈금 중심~중심 %s px 쪽이 메타데이터와 더 잘 맞아 그 값을 사용함.', extra)
            msg_add(it, ' %s의 픽셀 크기(%s nm)로 계산한 스케일바 값 %s nm가 표준값과 %s%% 다름. 사진 크기가 바뀌었을 수 있어 스케일바 측정값을 유지함.',
                    lab, fmt(p, 4), fmt(val, 1), fmt(dev * 100, 1))
    else:
        it.cal['px'] = 1.0
        set_cal_value(it, p)
        it.M = None
        it.ok = True
        it.msgWarn = False
        msg_set(it, '스케일바는 찾지 못했지만 %s의 픽셀 크기 %s nm를 적용함. 원본 해상도 그대로인 사진에서만 맞는 값임.', lab, fmt(p, 4))


def run_detect(it, progress=None):
    """사진 하나 감지 (백그라운드에서 호출). 결과는 소스 캐시에 저장"""
    src = it.src
    gray, s = src.analysis(progress)
    res = detect_gray(gray)
    if res and s < 1:
        res = refine_full(src, res, s)
        s_eff = 1.0
    else:
        s_eff = s
    out = {'res': res, 's': s_eff}
    src.detect_cache = out
    src.save_info()
    return out
