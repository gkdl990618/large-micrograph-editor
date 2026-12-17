"""설치 점검 (GitHub Actions의 Windows 빌드에서 실행)

시험용 사진을 만들어 열기 · 스케일 감지 · 자르기 · 스케일바 · 저장 · 레이아웃 · 화면 띄우기까지
한 번씩 해 보고, 하나라도 실패하면 0이 아닌 종료 코드로 끝남.
사용: python app/selftest.py
"""
import os
import sys
import time
import shutil
import tempfile

for _s in (sys.stdout, sys.stderr):      # 빌드 서버 콘솔(cp1252)에서도 한글 출력이 깨지지 않게
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

WORK = tempfile.mkdtemp(prefix='lme_selftest_')
os.environ['LME_DATA_DIR'] = os.path.join(WORK, 'data')     # 설정·캐시를 프로그램 폴더에 남기지 않음


def step(name, fn):
    t = time.time()
    r = fn()
    print('[ok] %-34s %.2fs' % (name, time.time() - t), flush=True)
    return r


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def make_images():
    import pyvips
    P = {}
    # 1) 비압축 8-bit TEM 모양: 오른쪽 아래 흰 막대 400 px + Hitachi .txt (0.5 nm/px)
    im = pyvips.Image.black(3000, 2200).linear(1, 100).cast('uchar')
    im = im.draw_rect(255, 2400, 2050, 400, 10, fill=True)
    P['tem'] = os.path.join(WORK, 'tem.tif')
    im.tiffsave(P['tem'])
    with open(os.path.join(WORK, 'tem.txt'), 'w') as f:
        f.write('[SemImageFile]\nPixelSize=0.5\n')
    # 2) LZW 압축 RGB, 63 MP (빠른 읽기 캐시 경로), 0.25 µm/px 해상도 태그
    rgb = pyvips.Image.black(9000, 7000, bands=3).linear([1, 1, 1], [205, 120, 185]).cast('uchar')
    rgb = rgb.draw_rect([90, 30, 110], 4000, 3000, 800, 600, fill=True)
    P['he'] = os.path.join(WORK, 'he.tif')
    rgb.tiffsave(P['he'], compression='lzw', xres=4000.0, yres=4000.0, resunit='cm')
    # 3) 16-bit 회색
    g = pyvips.Image.gaussnoise(3000, 2000, sigma=400, mean=3000).cast('ushort')
    P['g16'] = os.path.join(WORK, 'g16.tif')
    g.tiffsave(P['g16'], compression='lzw')
    return P


def core(P):
    import pyvips
    from lme import imgsrc, detect, geom, pixels
    from lme.model import Item, Doc, nmpp
    doc = Doc()
    S = doc.S
    items = {}
    for k in ('tem', 'he', 'g16'):
        src = imgsrc.Source(P[k])
        it = Item(src, doc.groups[0]['id'], 200.0, 'nm')
        out = detect.run_detect(it)
        detect.apply_detect(it, out['res'], out['s'])
        detect.apply_meta(it, src.meta)
        doc.items.append(it)
        items[k] = it
        print('     %s: kind=%s %dx%d meta=%s cal=%s' % (k, src.kind, src.w, src.h, src.meta, it.cal), flush=True)
    tem, he, g16 = items['tem'], items['he'], items['g16']
    check(tem.src.kind == 'raw', 'TEM: 비압축 직접 읽기가 아님')
    check(abs(tem.cal['px'] - 400) < 1.5, 'TEM: 스케일바 감지 실패 %s' % tem.cal)
    check(tem.ok and abs(nmpp(tem) - 0.5) < 0.01, 'TEM: 메타데이터 보정 실패 %s' % tem.cal)
    check(he.src.kind == 'cache', 'H&E: 캐시 경로가 아님 (%s)' % he.src.kind)
    check(abs(nmpp(he) - 250) < 0.5, 'H&E: 해상도 태그 보정 실패 %s' % he.cal)
    g16.cal.update(px=100.0, nm=10.0, unit='um')
    g = doc.groups[0]
    S['exp'].update(target=0, dpi=300)

    # TEM: 1 µm 자르기 + 200 nm 스케일바 → TIFF, 다시 열면 자동 보정
    g['crop'].update(on=True, wNm=1000.0, hNm=1000.0, square=True)
    g['bar'].update(nm=200.0)
    g['label'].update(unit='nm', show=True)
    tem.pos.update(x=1500, y=1000)
    img, o = pixels.compose_output(tem, doc)
    check((img.width, img.height) == (2000, 2000), 'TEM 출력 크기 %dx%d' % (img.width, img.height))
    check(img.bands == 1, 'TEM 회색 출력이 1채널이 아님')
    S['exp'].update(fmt='tiff', tcomp='lzw')
    p = os.path.join(WORK, 'tem_out.tif')
    pixels.save_image(img, p, S['exp'], o['q'], tem.src)
    m = imgsrc.meta_from_tiff(imgsrc.tiff_tags(p))
    check(m and abs(m['pixelNm'] - 0.5) < 1e-6, '저장한 TIFF의 배율 기록 %s' % m)

    # H&E: 12.5° 회전 + 500 µm 자르기 + 그림자·배경 → PNG, JPEG
    g['crop'].update(wNm=500000.0, hNm=500000.0)
    g['bar'].update(nm=100000.0, shOn=True)
    g['label'].update(unit='um')
    g['bg'].update(on=True)
    he.pos.update(x=4500, y=3500)
    he.r['deg'] = 12.5
    he.shapes = [{'t': 'arrow', 'x1': 4000, 'y1': 3200, 'x2': 4300, 'y2': 3400, 'color': '#ff3b30', 'w': 6,
                  'ds': 'solid', 'hs': 'none', 'he': 'tri', 'hz': 'mm'}]
    img, o = pixels.compose_output(he, doc)
    check((img.width, img.height) == (2000, 2000) and img.bands == 3, 'H&E 출력 %dx%d %d' % (img.width, img.height, img.bands))
    for fmt, ext in (('png', '.png'), ('jpeg', '.jpg')):
        S['exp']['fmt'] = fmt
        q = os.path.join(WORK, 'he_out' + ext)
        pixels.save_image(img, q, S['exp'], o['q'], he.src)
        r = pyvips.Image.new_from_file(q)
        check((r.width, r.height) == (2000, 2000), '%s 저장 크기' % fmt)

    # 16-bit: 16-bit 그대로 TIFF
    g['bg'].update(on=False)
    g['bar'].update(shOn=False, nm=50000.0)
    g['crop'].update(wNm=200000.0, hNm=200000.0)
    g16.pos.update(x=1500, y=1000)
    img, o = pixels.compose_output(g16, doc)
    S['exp']['fmt'] = 'tiff'
    q = os.path.join(WORK, 'g16_out.tif')
    pixels.save_image(img, q, S['exp'], o['q'], g16.src)
    check(pyvips.Image.new_from_file(q).format == 'ushort', '16-bit 출력이 16-bit가 아님')

    # 스케일바 표시 방식 (막대만 / 숫자만)
    for line, show in ((True, False), (False, True)):
        g['bar']['line'], g['label']['show'] = line, show
        img, o = pixels.compose_output(tem, doc)
    g['bar']['line'], g['label']['show'] = True, True

    # 레이아웃
    S['lay'].update(cols=2)
    G = geom.lay_geom([tem, he], doc)
    lay = pixels.compose_layout(doc, G)
    S['exp']['fmt'] = 'png'
    pixels.save_image(lay, os.path.join(WORK, 'layout.png'), S['exp'])
    check(lay.width > 1000, '레이아웃 크기')


def gui(P):
    import tkinter as tk
    try:
        try:
            from tkinterdnd2 import TkinterDnD
            root = TkinterDnD.Tk()
            print('     tkdnd: ok', flush=True)
        except Exception as e:
            print('     tkdnd 사용 불가: %r' % e, flush=True)
            root = tk.Tk()
    except tk.TclError as e:
        print('     화면을 만들 수 없는 환경이라 화면 점검은 건너뜀: %s' % e, flush=True)
        return
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *a: errors.append(a)
    from lme.app import App
    from lme.appicon import set_icon
    set_icon(root)
    app = App(root, [P['tem'], P['he']])
    t = time.time()
    while time.time() - t < 120:
        root.update()
        if not app.loading and len(app.doc.items) == 2:
            break
        time.sleep(0.05)
    check(len(app.doc.items) == 2, '화면에서 사진을 불러오지 못함')
    for tab in ('cal', 'crop', 'adj', 'bar', 'shp', 'exp'):
        app.set_tab(tab)
        root.update()
    app.set_show('result')
    root.update()
    app.toggle_layout()
    for _ in range(20):
        root.update()
        time.sleep(0.05)
    app.toggle_layout()
    root.update()
    root.destroy()
    check(not errors, '화면 오류: %r' % (errors[:1],))


def main():
    t0 = time.time()
    print('Python', sys.version.split()[0], sys.executable, flush=True)

    def imports():
        import numpy
        import pyvips
        import skia
        import tkinter
        print('     numpy %s · pyvips %s (libvips %d.%d.%d) · skia %s · Tk %s' % (
            numpy.__version__, pyvips.__version__, pyvips.version(0), pyvips.version(1), pyvips.version(2),
            getattr(skia, '__version__', '?'), tkinter.TkVersion), flush=True)
    step('모듈 불러오기', imports)
    P = step('시험 사진 만들기', make_images)
    step('열기·감지·자르기·저장·레이아웃', lambda: core(P))
    step('화면', lambda: gui(P))
    print('SELFTEST OK %.1fs' % (time.time() - t0), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print('SELFTEST FAILED', flush=True)
        sys.exit(1)
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
