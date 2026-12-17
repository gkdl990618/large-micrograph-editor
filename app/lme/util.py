"""공통 도우미 함수"""
import math
import os
import sys
import json
import traceback

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # .../app
ROOT_DIR = os.path.dirname(APP_DIR)                                        # 휴대용 폴더


def clamp(v, a, b):
    return max(a, min(b, v))


def js_round(v):
    """JavaScript Math.round와 같은 반올림 (0.5는 항상 위로)"""
    return math.floor(v + 0.5)


def fmt(v, d=2):
    """숫자를 소수점 d자리까지 반올림해 불필요한 0 없이 표시 (JS fmt와 동일)"""
    if v is None or not math.isfinite(v):
        return '-'
    m = 10 ** d
    r = js_round(v * m) / m
    if r == int(r):
        return str(int(r))
    s = ('%.' + str(d) + 'f') % r
    return s.rstrip('0').rstrip('.')


def norm_deg(d):
    return ((d % 360) + 540) % 360 - 180


def nice_num(v):
    best, bd = v, 1e9
    if not v or v <= 0:
        return v
    for k in range(-3, 7):
        for m in (1, 2, 2.5, 5):
            c = m * 10 ** k
            d = abs(math.log(v / c))
            if d < bd:
                bd, best = d, c
    return best


def hex_rgb(h):
    h = (h or '#000000').lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    try:
        n = int(h[:6], 16)
    except ValueError:
        n = 0
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def is_gray_hex(h):
    r, g, b = hex_rgb(h)
    return r == g == b


UNITS = {'nm': 1.0, 'um': 1000.0, 'mm': 1e6}
UNIT_LABEL = {'nm': 'nm', 'um': 'µm', 'mm': 'mm'}


def nm_to(v, unit):
    return v / UNITS.get(unit, 1.0)


def to_nm(v, unit):
    return v * UNITS.get(unit, 1.0)


def fmt_len(nm, unit, d=2):
    return fmt(nm_to(nm, unit), d) + ' ' + UNIT_LABEL.get(unit, unit)


def config_dir():
    """설정 파일 위치: 휴대용 폴더에 쓸 수 있으면 그 안, 아니면 사용자 폴더"""
    cands = [os.path.join(ROOT_DIR, 'settings')]
    if os.environ.get('LME_DATA_DIR'):          # 점검·시험용: 설정 위치를 따로 지정
        cands = [os.path.join(os.environ['LME_DATA_DIR'], 'settings')]
    base = os.environ.get('APPDATA') or os.path.join(os.path.expanduser('~'), '.config')
    cands.append(os.path.join(base, 'LargeMicrographEditor'))
    for d in cands:
        try:
            os.makedirs(d, exist_ok=True)
            tp = os.path.join(d, '.write_test')
            with open(tp, 'w') as f:
                f.write('ok')
            os.remove(tp)
            return d
        except Exception:
            continue
    return None


def load_json(path, default=None):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    try:
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except Exception:
        log_exc()
        return False


LOG_PATH = None


def log_exc(msg=''):
    """오류를 error.log에 기록 (프로그램은 계속 실행)"""
    try:
        global LOG_PATH
        if LOG_PATH is None:
            d = config_dir() or APP_DIR
            LOG_PATH = os.path.join(d, 'error.log')
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            import time
            f.write('\n[%s] %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))
            f.write(traceback.format_exc())
    except Exception:
        pass
    if os.environ.get('LME_DEBUG'):
        traceback.print_exc()


def app_version():
    try:
        with open(os.path.join(APP_DIR, 'VERSION'), encoding='utf-8-sig') as f:
            lines = f.read().split()
            return (lines[0] if lines else 'dev'), (lines[1] if len(lines) > 1 else '')
    except Exception:
        return 'dev', ''


def safe_name(s):
    out = ''.join('_' if c in '\\/:*?"<>|' else c for c in s)
    return out.strip() or 'image'


def unique_path(d, name):
    base, ext = os.path.splitext(name)
    p = os.path.join(d, name)
    k = 2
    while os.path.exists(p) and k < 10000:
        p = os.path.join(d, '%s_%d%s' % (base, k, ext))
        k += 1
    return p


IS_WIN = sys.platform.startswith('win')
