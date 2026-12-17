"""대용량 사진 읽기
- 비압축 TIFF: 파일을 직접 매핑해서 필요한 부분만 읽음 (캐시 없음)
- 타일 TIFF·작은 사진: 그대로 임의 접근
- 압축 strip TIFF 등: 처음 한 번 무손실 타일 피라미드 캐시를 만든 뒤 캐시에서 읽음
- 화면용 축소본(proxy)과 자동 감지 결과는 캐시 폴더에 저장해 두 번째부터 바로 열림
"""
import os
import re
import math
import time
import json
import struct
import shutil
import hashlib

import numpy as np
import pyvips

from .util import ROOT_DIR, log_exc

SMALL = 60e6           # 이보다 화소가 적은 사진은 캐시 없이 메모리에서 처리
PROXY = 2048           # 화면용 축소본 긴 변
ANAL = 6000            # 스케일바 자동 감지용 분석 영상 긴 변 (이보다 작으면 원본 해상도 그대로)
CACHE_LIMIT = 20e9     # 캐시 폴더 최대 크기
IMG_EXT = ('.tif', '.tiff', '.btf', '.tf8', '.jpg', '.jpeg', '.png', '.bmp', '.webp', '.gif', '.jp2', '.svs')


# ---------------------------------------------------------------- 캐시 폴더
_CACHE = {'dir': None}


def cache_dir():
    if _CACHE['dir'] is None:
        _CACHE['dir'] = ''
        cands = [os.path.join(ROOT_DIR, 'cache'),
                 os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'LargeMicrographEditor', 'cache')]
        if os.environ.get('LME_DATA_DIR'):      # 점검·시험용: 캐시 위치를 따로 지정
            cands = [os.path.join(os.environ['LME_DATA_DIR'], 'cache')]
        for d in cands:
            try:
                os.makedirs(d, exist_ok=True)
                tp = os.path.join(d, '.write_test')
                with open(tp, 'w') as f:
                    f.write('ok')
                os.remove(tp)
                _CACHE['dir'] = d
                break
            except Exception:
                continue
    return _CACHE['dir']


def cache_key(path):
    st = os.stat(path)
    ap = os.path.abspath(path)
    if os.name == 'nt':
        ap = ap.lower()
    return hashlib.sha1(('%s|%d|%d' % (ap, st.st_size, int(st.st_mtime))).encode('utf-8')).hexdigest()[:20]


def cache_files():
    d = cache_dir()
    out = []
    if not d:
        return out
    for n in os.listdir(d):
        fp = os.path.join(d, n)
        if os.path.isfile(fp) and not n.startswith('.'):
            st = os.stat(fp)
            out.append((st.st_mtime, st.st_size, fp, n[:20]))
    return out


def cache_prune(keep=()):
    fs = sorted(cache_files())
    total = sum(f[1] for f in fs)
    for mt, sz, fp, key in fs:
        if total <= CACHE_LIMIT:
            break
        if key in keep:
            continue
        try:
            os.remove(fp)
            total -= sz
        except OSError:
            pass


def touch(fp):
    try:
        os.utime(fp, None)
    except OSError:
        pass


# ---------------------------------------------------------------- TIFF 태그 직접 읽기
_TS = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 16: 8, 17: 8, 18: 8}
_FMT = {1: 'B', 3: 'H', 4: 'I', 16: 'Q', 6: 'b', 8: 'h', 9: 'i', 17: 'q', 11: 'f', 12: 'd'}


def tiff_tags(path):
    """첫 번째 IFD의 태그를 dict로 반환 (TIFF가 아니면 None)"""
    with open(path, 'rb') as f:
        h = f.read(16)
        if h[:2] == b'II':
            e = '<'
        elif h[:2] == b'MM':
            e = '>'
        else:
            return None
        magic = struct.unpack(e + 'H', h[2:4])[0]
        if magic == 42:
            big, ifd = False, struct.unpack(e + 'I', h[4:8])[0]
        elif magic == 43:
            big, ifd = True, struct.unpack(e + 'Q', h[8:16])[0]
        else:
            return None
        f.seek(ifd)
        if big:
            n = struct.unpack(e + 'Q', f.read(8))[0]
            ent, cf, inl = 20, 'Q', 8
        else:
            n = struct.unpack(e + 'H', f.read(2))[0]
            ent, cf, inl = 12, 'I', 4
        if n > 4096:
            return None
        raw = f.read(n * ent)
        tags = {'_endian': e}
        for i in range(n):
            b = raw[i * ent:(i + 1) * ent]
            if len(b) < ent:
                break
            tag, typ = struct.unpack(e + 'HH', b[:4])
            cnt = struct.unpack(e + cf, b[4:4 + inl])[0]
            if typ not in _TS or cnt > 20_000_000:
                continue
            sz = _TS[typ] * cnt
            vb = b[4 + inl:]
            if sz <= inl:
                data = vb[:sz]
            else:
                off = struct.unpack(e + cf, vb)[0]
                pos = f.tell()
                f.seek(off)
                data = f.read(sz)
                f.seek(pos)
            if typ == 2:
                tags[tag] = data.split(b'\0')[0].decode('utf-8', 'replace')
            elif typ in (5, 10):
                v = struct.unpack(e + ('I' if typ == 5 else 'i') * (2 * cnt), data)
                tags[tag] = [v[k] / v[k + 1] if v[k + 1] else 0.0 for k in range(0, len(v), 2)]
            elif typ in _FMT:
                tags[tag] = list(struct.unpack(e + _FMT[typ] * cnt, data))
    return tags


def tiff_layout(tags):
    """'raw'(비압축·연속 저장, 직접 읽기 가능) / 'tiled' / None"""
    if not tags:
        return None
    g = lambda k, d=None: tags[k][0] if isinstance(tags.get(k), list) and tags[k] else d
    if 322 in tags:
        return {'kind': 'tiled'}
    if g(259, 1) != 1 or g(284, 1) != 1 or g(274, 1) != 1 or g(262) not in (0, 1, 2):
        return None
    w, hgt, spp = g(256), g(257), g(277, 1)
    bits = tags.get(258) or [1]
    if not w or not hgt or len(set(bits)) != 1 or bits[0] not in (8, 16) or g(339, 1) not in (1, 2):
        return None
    if bits[0] == 16 and tags['_endian'] == '>':
        return None
    offs, cnts = tags.get(273), tags.get(279)
    if not offs or not cnts or len(offs) != len(cnts):
        return None
    rowb = w * spp * bits[0] // 8
    rps = min(g(278, hgt), hgt)
    for i in range(len(offs) - 1):
        if offs[i + 1] != offs[i] + cnts[i] or cnts[i] != rps * rowb:
            return None
    if sum(cnts) < rowb * hgt:
        return None
    return {'kind': 'raw', 'offset': offs[0], 'width': w, 'height': hgt, 'bands': spp,
            'format': ('short' if g(339, 1) == 2 else 'ushort') if bits[0] == 16 else ('char' if g(339, 1) == 2 else 'uchar')}


# ---------------------------------------------------------------- 배율 메타데이터 (모두 nm/px로 반환)
_UNIT = {'micron': 1.0, 'um': 1.0, 'µm': 1.0, 'μm': 1.0, '\\u00b5m': 1.0, 'microns': 1.0, 'micrometer': 1.0,
         'nm': 1e-3, 'nanometer': 1e-3, 'mm': 1e3, 'millimeter': 1e3, 'cm': 1e4}
MAX_DPI_UM = 25400.0 / 1200    # 1200 dpi 이하는 화면/인쇄용 기본값으로 보고 배율로 쓰지 않음


def parse_hitachi(text):
    """Hitachi 등 장비의 텍스트 메타데이터: PixelSize = x (nm)"""
    if not text:
        return None
    m = re.search(r'^\s*PixelSize\s*[=:]\s*([0-9.eE+-]+)', text, re.M | re.I)
    if not m:
        return None
    try:
        v = float(m.group(1))
    except ValueError:
        return None
    if not (v > 0 and math.isfinite(v)):
        return None
    mag = re.search(r'^\s*Magnification\s*[=:]\s*([^\r\n]+)', text, re.M | re.I)
    return {'pixelNm': v, 'mag': mag.group(1).strip() if mag else None}


def meta_from_tiff(tags):
    """TIFF 메타데이터에서 배율(nm/px)을 찾음: dict(pixelNm, src) 또는 None"""
    if not tags:
        return None
    desc = tags.get(270) if isinstance(tags.get(270), str) else ''
    try:
        h = parse_hitachi(desc)
        if h:
            return {'pixelNm': h['pixelNm'], 'src': 'tiff'}
        m = re.search(r'\bMPP\s*=\s*([0-9.]+)', desc)
        if m and 0 < float(m.group(1)) < 1000:
            return {'pixelNm': float(m.group(1)) * 1000, 'src': 'mpp'}
        m = re.search(r'PhysicalSizeX="([0-9.eE+-]+)"', desc)
        if m:
            u = re.search(r'PhysicalSizeXUnit="([^"]+)"', desc)
            f = _UNIT.get((u.group(1) if u else 'µm').lower())
            if f and float(m.group(1)) > 0:
                return {'pixelNm': float(m.group(1)) * f * 1000, 'src': 'ome'}
        xr = tags.get(282, [0])[0]
        if desc.startswith('ImageJ=') and xr > 0:
            u = re.search(r'^unit=(.+)$', desc, re.M)
            f = _UNIT.get(u.group(1).strip().lower()) if u else None
            if f:
                return {'pixelNm': f / xr * 1000, 'src': 'imagej'}
        unit = tags.get(296, [2])[0]
        if xr > 0 and unit in (2, 3):
            um = (25400.0 if unit == 2 else 10000.0) / xr
            if um < MAX_DPI_UM:
                return {'pixelNm': um * 1000, 'src': 'res'}
    except Exception:
        pass
    return None


META_LABEL = {'txt': '메타데이터(.txt)', 'tiff': 'TIFF 내장 메타데이터', 'mpp': 'TIFF 설명(MPP)',
              'ome': 'OME 메타데이터', 'imagej': 'ImageJ 보정값', 'res': 'TIFF 해상도', 'file': '파일 해상도'}


def sibling_txt(path):
    """사진과 같은 이름의 .txt (Hitachi 메타데이터)"""
    d, fn = os.path.split(path)
    base = os.path.splitext(fn)[0].lower()
    try:
        for n in os.listdir(d or '.'):
            if n.lower().endswith('.txt') and os.path.splitext(n)[0].lower() == base:
                return os.path.join(d, n)
    except OSError:
        pass
    return None


# ---------------------------------------------------------------- 공통 영상 처리
def orientation(img):
    try:
        return img.get('orientation') if img.get_typeof('orientation') else 1
    except Exception:
        return 1


def open_original(path):
    img = pyvips.Image.new_from_file(path, access='sequential')
    if orientation(img) > 1:
        img = pyvips.Image.new_from_file(path, access='random').autorot()
    return img


def build_cache(path, out, progress=None):
    """원본을 한 번 읽어 무손실(비압축) 타일 피라미드 TIFF 캐시를 만듦"""
    src = open_original(path)
    tmp = out + '.part'
    if progress:
        src.set_progress(True)
        src.signal_connect('eval', lambda im, p: progress(p.percent))
    try:
        src.tiffsave(tmp, tile=True, pyramid=True, tile_width=512, tile_height=512, bigtiff=True, compression='none')
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


DEEP = ('ushort', 'short', 'uint', 'int', 'float', 'double')


def norm_color(img):
    """알파 제거, CMYK·Lab 등은 sRGB로"""
    if img.hasalpha():
        img = img.flatten(background=0)
    it = img.interpretation
    if it in ('cmyk', 'lab', 'labs', 'labq', 'lch', 'cmc', 'xyz', 'yxy', 'scrgb', 'hsv'):
        img = img.colourspace('srgb')
    return img


def to_display(img, lo=0.0, hi=255.0):
    """화면 표시용 8-bit RGB (16-bit 등은 lo~hi를 0~255로 선형 변환)"""
    img = norm_color(img)
    if img.format in DEEP:
        k = 255.0 / max(1e-9, hi - lo)
        img = img.linear(k, -lo * k)
    if img.format != 'uchar':
        img = img.cast('uchar')
    if img.bands == 1:
        img = img.bandjoin([img, img])
    elif img.bands == 2:
        img = img[0].bandjoin([img[0], img[0]])
    elif img.bands > 3:
        img = img.extract_band(0, n=3)
    return img.copy(interpretation='srgb')


def gray_np(img_disp):
    """8-bit RGB → 회색값 (0.299R + 0.587G + 0.114B, 현미경 사진 편집기와 같은 식)"""
    a = np.ndarray(buffer=img_disp.write_to_memory(), dtype=np.uint8,
                   shape=(img_disp.height, img_disp.width, img_disp.bands))
    if a.shape[2] == 1:
        return a[:, :, 0].copy()
    r, g, b = a[:, :, 0].astype(np.uint32), a[:, :, 1].astype(np.uint32), a[:, :, 2].astype(np.uint32)
    return ((r * 299 + g * 587 + b * 114) // 1000).astype(np.uint8)


def vips_to_np(img):
    return np.ndarray(buffer=img.write_to_memory(), dtype=np.uint8, shape=(img.height, img.width, img.bands))


def np_to_vips(a):
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    b = a.shape[2] if a.ndim == 3 else 1
    return pyvips.Image.new_from_memory(a.tobytes(), w, h, b, 'uchar')


# ---------------------------------------------------------------- 사진 한 장
class Source:
    def __init__(self, path, progress=None, status=None):
        self.path = path
        self.name = os.path.basename(path)
        info = pyvips.Image.new_from_file(path)            # 헤더만 읽음
        self.icc = info.get('icc-profile-data') if info.get_typeof('icc-profile-data') else None
        self.interp = info.interpretation
        tags = None
        if path.lower().endswith(('.tif', '.tiff', '.btf', '.tf8', '.svs')):
            try:
                tags = tiff_tags(path)
            except Exception:
                tags = None
        # 배율 메타데이터: 같은 이름 .txt (Hitachi) > TIFF 내장 > 파일 해상도
        self.meta = None
        txt = sibling_txt(path)
        if txt:
            try:
                with open(txt, encoding='utf-8', errors='replace') as f:
                    h = parse_hitachi(f.read())
                if h:
                    self.meta = {'pixelNm': h['pixelNm'], 'src': 'txt', 'mag': h.get('mag')}
            except Exception:
                pass
        if not self.meta:
            self.meta = meta_from_tiff(tags)
        if not self.meta and not tags:
            try:
                xr = info.get('xres')
                if xr > 0 and 1000.0 / xr < MAX_DPI_UM:
                    self.meta = {'pixelNm': 1e6 / xr, 'src': 'file'}
            except Exception:
                pass
        lay = tiff_layout(tags) if tags else None
        self.key = cache_key(path)
        self.cpath = None
        ori = orientation(info)
        if lay and lay['kind'] == 'raw' and ori <= 1 and lay['width'] == info.width and lay['height'] == info.height:
            self.kind = 'raw'
            self.full = pyvips.Image.rawload(path, lay['width'], lay['height'], lay['bands'],
                                             offset=lay['offset'], format=lay['format'],
                                             interpretation=info.interpretation)
        elif (lay and lay['kind'] == 'tiled') or info.width * info.height <= SMALL:
            self.kind = 'file'
            img = pyvips.Image.new_from_file(path, access='random')
            if ori > 1:
                img = img.autorot()
            if info.width * info.height <= SMALL and not (lay and lay['kind'] == 'tiled'):
                img = img.copy_memory()
            self.full = img
        else:
            self.kind = 'cache'
            d = cache_dir()
            self.cpath = os.path.join(d, self.key + '.tif') if d else None
            if self.cpath and not os.path.isfile(self.cpath):
                bpp = {'uchar': 1, 'char': 1, 'ushort': 2, 'short': 2}.get(info.format, 4)
                need = info.width * info.height * info.bands * bpp * 1.4 + 1e9
                cache_prune(keep={self.key})
                if shutil.disk_usage(d).free > need:
                    if status:
                        status('처음 여는 압축 사진: 빠른 읽기용 캐시 만드는 중 (한 번만): ' + self.name)
                    build_cache(path, self.cpath, progress)
                else:
                    self.cpath = None
                    if status:
                        status('디스크 공간이 부족해 캐시 없이 엶 (느릴 수 있음): ' + self.name)
            if self.cpath:
                touch(self.cpath)
                self.full = pyvips.Image.new_from_file(self.cpath, access='random')
            else:
                self.kind = 'file'
                img = pyvips.Image.new_from_file(path, access='random')
                self.full = img.autorot() if ori > 1 else img
        self.w, self.h = self.full.width, self.full.height
        self.bands, self.format = self.full.bands, self.full.format
        self.deep = self.format in DEEP
        self.npages = 1
        if self.kind == 'cache':
            try:
                self.npages = self.full.get('n-pages')
            except Exception:
                self.npages = 1
        try:
            self.res = (info.get('xres'), info.get('yres'))
        except Exception:
            self.res = None
        self.lo, self.hi = 0.0, 255.0
        self.proxy = None
        self.anal = None          # (회색 numpy, 배율) 자동 감지용
        self.detect_cache = None
        self._load_cached(progress)

    # ---------- 축소본 / 분석 영상
    def _paths(self):
        d = cache_dir()
        if not d:
            return None, None
        return os.path.join(d, self.key + '_proxy.v'), os.path.join(d, self.key + '_info.json')

    def _load_cached(self, progress):
        pp, jp = self._paths()
        if pp and os.path.isfile(pp) and jp and os.path.isfile(jp):
            try:
                with open(jp, encoding='utf-8') as f:
                    j = json.load(f)
                p = pyvips.Image.new_from_file(pp).copy_memory()
                if abs(p.width / self.w - p.height / self.h) < 0.01 and j.get('ver') == 2:
                    self.proxy = p
                    self.lo, self.hi = j.get('lo', 0.0), j.get('hi', 255.0)
                    self.detect_cache = j.get('detect')
                    touch(pp)
                    touch(jp)
                    return
            except Exception:
                pass
        self.make_analysis(progress)

    def save_info(self):
        pp, jp = self._paths()
        if not jp:
            return
        try:
            with open(jp, 'w', encoding='utf-8') as f:
                json.dump({'ver': 2, 'lo': self.lo, 'hi': self.hi, 'detect': self.detect_cache}, f)
        except Exception:
            log_exc('save_info')

    def level(self, sc):
        """배율 sc(<1)로 볼 때 쓸 피라미드 단계: (영상, 원본 대비 축소 배수)"""
        if self.kind == 'cache' and self.npages > 1 and sc < 0.5:
            n = min(self.npages - 1, int(math.floor(math.log2(1.0 / sc))))
            if n > 0:
                img = pyvips.Image.new_from_file(self.cpath, page=n, access='random')
                return img, self.w / img.width
        return self.full, 1.0

    def _shrunk(self, maxside, progress=None):
        """원본을 maxside 이하로 줄인 영상 (박스 평균 후 lanczos)"""
        k = min(1.0, maxside / max(self.w, self.h))
        if k >= 1.0:
            return self.full, 1.0
        if self.kind == 'cache':
            img, f = self.level(k)
            r = k * f
            t = img.resize(r, kernel='lanczos3') if r < 1 else img
        else:
            img = self.full
            n = int(1 / k) if k < 1 else 1
            if n >= 2:
                img = img.shrink(n, n)
            r = k * self.w / img.width
            t = img.resize(r, kernel='lanczos3') if r < 1 else img
        return t, t.width / self.w

    def make_analysis(self, progress=None):
        """원본을 한 번 읽어 자동 감지용 분석 영상과 화면용 축소본을 함께 만듦"""
        a, s = self._shrunk(ANAL, progress)
        a = norm_color(a)
        if progress and a is not self.full:
            a.set_progress(True)
            a.signal_connect('eval', lambda im, p: progress(p.percent))
        a = a.copy_memory()
        if self.deep:
            try:
                st = a.stats()
                lo, hi = st(0, 0)[0], st(1, 0)[0]
                if hi <= lo:
                    hi = lo + 1
                self.lo, self.hi = float(lo), float(hi)
            except Exception:
                self.lo, self.hi = 0.0, 65535.0
        disp = to_display(a, self.lo, self.hi).copy_memory()
        self.anal = (gray_np(disp), s)
        k = min(1.0, PROXY / max(disp.width, disp.height))
        p = disp.resize(k, kernel='lanczos3') if k < 1 else disp
        self.proxy = p.copy_memory()
        pp, jp = self._paths()
        if pp:
            try:
                self.proxy.write_to_file(pp)
            except Exception:
                pass
        self.save_info()

    def analysis(self, progress=None):
        if self.anal is None:
            self.make_analysis(progress)
        return self.anal

    def gray_region(self, x0, y0, w, h):
        """원본 해상도 회색값 영역 (자동 감지 다듬기용)"""
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        w, h = min(int(w), self.w - x0), min(int(h), self.h - y0)
        if w <= 0 or h <= 0:
            return None
        r = to_display(self.full.crop(x0, y0, w, h), self.lo, self.hi)
        return gray_np(r)

    def thumb(self, size=96):
        p = self.proxy
        k = size / max(p.width, p.height)
        return p.resize(k, kernel='lanczos3') if k < 1 else p

    def getpoint(self, x, y):
        try:
            return self.full.getpoint(int(x), int(y))
        except Exception:
            return None

    @property
    def proxy_k(self):
        return self.proxy.width / self.w
