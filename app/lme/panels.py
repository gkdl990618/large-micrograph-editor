"""오른쪽 설정 탭 (1. 보정 ~ 6. 내보내기)과 왼쪽 그룹 상자"""
import math
import tkinter as tk
from tkinter import ttk

import skia

from .util import clamp, fmt, norm_deg, nm_to, to_nm, UNIT_LABEL, js_round
from .i18n import tr
from .model import nmpp, D, SZ, STOPS, REC, CAP0, FONTS, HEADK, hz_w, hz_l, msg_text
from .widgets import ScrollFrame, Seg, ColorButton, PickMenu, row, note
from . import geom, draw, pixels, theme

LEN_KEYS = ('crop.wNm', 'crop.hNm', 'bar.nm')
UNITS3 = [('nm', 'nm'), ('um', 'µm'), ('mm', 'mm')]
HEADS = [('none', '없음'), ('tri', '삼각형'), ('open', '열린 화살표'), ('stealth', '스텔스'), ('diamond', '다이아몬드'), ('oval', '원')]
SZN = {'s': '작게', 'm': '보통', 'l': '크게'}


def _pick_img(P, kind, v, w=72, h=22):
    """선 모양·화살표 머리 그림 (메뉴용)"""
    surf = draw.surface(w, h)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    col = draw.color(P['ink'])
    lw = 2.0
    if kind == 'ds':
        p = skia.Paint(AntiAlias=True, Color=col, Style=skia.Paint.kStroke_Style, StrokeWidth=lw,
                       StrokeCap=skia.Paint.kRound_Cap if v != 'dash' else skia.Paint.kButt_Cap)
        if v == 'dash':
            p.setPathEffect(skia.DashPathEffect.Make([6, 4], 0))
        elif v == 'dot':
            p.setPathEffect(skia.DashPathEffect.Make([0.01, 4.5], 0))
        c.drawLine(6, h / 2, w - 6, h / 2, p)
    else:
        typ, dr, hz = v
        k = 2.1
        L, Wd = lw * k * HEADK[hz_l(hz)], lw * k * HEADK[hz_w(hz)] / 2
        cx, y = w / 2, h / 2
        if typ == 'none':
            p = skia.Paint(AntiAlias=True, Color=draw.color(P['mute']), Style=skia.Paint.kStroke_Style, StrokeWidth=1.6)
            c.drawCircle(cx, y, 6, p)
            c.drawLine(cx - 4.2, y + 4.2, cx + 4.2, y - 4.2, p)
        else:
            tip = cx if typ in ('diamond', 'oval') else cx + dr * L / 2
            draw.arrow_head(c, typ, tip, y, 0 if dr > 0 else math.pi, L, Wd, lw, col)
    return theme.png_photo(draw.snapshot_rgba(surf))


class PanelsMixin:
    # ================================================================ 값 읽기·쓰기 (data-k와 같은 방식)
    def tgt(self, a):
        it = self.cur()
        if a == 'cal':
            return it.cal if it else None
        if a == 'pos':
            return it.pos if it else None
        if a == 'rot':
            return it.r if it else None
        if a == 'adj':
            return it.adj if it else None
        if a == 'bd':
            return it.bd if it else None
        if a in ('crop', 'bar', 'label', 'bg'):
            return self.G()[a]
        if a == 'cap':
            return self.cur_cap()
        return self.S.get(a)

    def getK(self, k):
        if k == 'bar.mode':
            g = self.G()
            return 'text' if g['bar'].get('line', True) is False else ('bar' if not g['label']['show'] else 'both')
        a, b = k.split('.')
        t = self.tgt(a)
        if t is None:
            return None
        return t.get('deg' if a == 'rot' else b)

    def setK(self, k, v):
        if k == 'bar.mode':
            g = self.G()
            g['bar']['line'] = v != 'text'
            g['label']['show'] = v != 'bar'
            return
        a, b = k.split('.')
        t = self.tgt(a)
        if t is not None:
            t['deg' if a == 'rot' else b] = v

    def cur_cap(self):
        caps = self.S['lay'].setdefault('caps', [])
        if 0 <= self.doc.cap_sel < len(caps):
            return caps[self.doc.cap_sel]
        return None

    def disp(self, k, v):
        """저장값 → 표시값"""
        if v is None:
            return ''
        if k in SZ:
            return fmt(v * self.kcur(), 1)
        if k in LEN_KEYS:
            return fmt(nm_to(v, self.S['opt']['unit']), 4)
        if isinstance(v, float) or isinstance(v, int):
            return fmt(v, 4)
        return str(v)

    def set_value(self, k, v, hold=False):
        """입력칸이 바뀜 (현미경 사진 편집기의 input 처리와 같음)"""
        it = self.cur()
        S = self.S
        if k == 'opt.prop':
            o = self.out_geom()
            sh = min(o['W'], o['H']) if o else 1000
            for s in SZ:
                if s != 'bd.w':
                    a, b = s.split('.')
                    t = self.tgt(a)
                    if t is not None:
                        t[b] = t[b] * (1000 / sh if v else sh / 1000)
            for x in self.doc.items:
                ox = self.out_geom(x)
                hh = min(ox['W'], ox['H']) if ox else 1000
                x.bd['w'] *= (1000 / hh if v else hh / 1000)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if k in SZ:
                v = v / self.kcur()
            if k in LEN_KEYS:
                v = to_nm(v, S['opt']['unit'])
        if k.startswith('cap.') and self.cur_cap() is None:
            c = dict(CAP0)
            S['lay']['caps'].append(c)
            self.doc.cap_sel = len(S['lay']['caps']) - 1
        if k == 'rot.deg':
            v = norm_deg(v)
        if k == 'bar.color' and self.G()['label']['color'] == self.G()['bar']['color']:
            self.G()['label']['color'] = v
        if k == 'cal.px' and it:
            it.M = None
        if k in ('cal.nm', 'cal.unit') and it:
            if not hold:
                it.ok = True
            self.doc.lastNm = v if k == 'cal.nm' else it.cal['nm']
            self.doc.lastUnit = v if k == 'cal.unit' else it.cal['unit']
        if k == 'crop.square' and v:
            self.G()['crop']['hNm'] = self.G()['crop']['wNm']
        self.setK(k, v)
        self.sync()
        self.update()

    # ---------- 입력칸 연결
    def b_num(self, parent, k, width=9, hold=False, confirm=False):
        var = tk.StringVar()
        e = ttk.Entry(parent, textvariable=var, width=width)
        if confirm:
            e._confirm = True

        def on(*a):
            if self._syncing:
                return
            try:
                v = float(var.get().replace(',', '.'))
            except ValueError:
                return
            if not math.isfinite(v):
                return
            self.set_value(k, v, hold)
        var.trace_add('write', on)
        self.binds.append({'k': k, 'kind': 'num', 'var': var, 'w': e})
        return e

    def b_text(self, parent, k, width=20):
        var = tk.StringVar()
        e = ttk.Entry(parent, textvariable=var, width=width)

        def on(*a):
            if not self._syncing:
                self.set_value(k, var.get())
        var.trace_add('write', on)
        self.binds.append({'k': k, 'kind': 'text', 'var': var, 'w': e})
        return e

    def b_chk(self, parent, k, text):
        var = tk.BooleanVar()
        c = ttk.Checkbutton(parent, text=tr(text), variable=var,
                            command=lambda: None if self._syncing else self.set_value(k, bool(var.get())))
        self.binds.append({'k': k, 'kind': 'chk', 'var': var, 'w': c})
        return c

    def b_seg(self, parent, k, opts, **kw):
        s = Seg(parent, opts, lambda v: self.on_seg(k, v), **kw)
        self.binds.append({'k': k, 'kind': 'seg', 'w': s})
        return s

    def on_seg(self, k, v, hold=False):
        if k == 'bar.anchor' and v == 'custom':
            o = self.out_geom()
            gb = o and geom.layout_bar(o['W'], o['H'], o['q'], self.G(), self.S)
            if gb:
                B = self.G()['bar']
                B['cx'] = gb['gx'] / gb['fx'] if gb['fx'] else 0
                B['cy'] = gb['gy'] / gb['fy'] if gb['fy'] else 0
        self.set_value(k, v, hold)

    def b_combo(self, parent, k, opts, width=8, hold=False):
        cb = ttk.Combobox(parent, values=[tr(t) for _, t in opts], state='readonly', width=width)
        cb.bind('<<ComboboxSelected>>', lambda e: self.set_value(k, opts[cb.current()][0], hold))
        self.binds.append({'k': k, 'kind': 'combo', 'w': cb, 'opts': opts})
        return cb

    def b_color(self, parent, k):
        b = ColorButton(parent, self.P, lambda v: self.set_value(k, v))
        self.binds.append({'k': k, 'kind': 'color', 'w': b})
        return b

    def b_scale(self, parent, k, lo, hi, length=150, res=None):
        var = tk.DoubleVar()

        def on(v):
            if self._syncing:
                return
            v = float(v)
            if res:
                v = round(v / res) * res
            self.set_value(k, v)
        s = ttk.Scale(parent, from_=lo, to=hi, orient='horizontal', variable=var, length=length, command=on)
        self.binds.append({'k': k, 'kind': 'scale', 'var': var, 'w': s})
        return s

    # ================================================================ 탭 만들기
    def build_panel(self, parent):
        self.binds = []
        self._syncing = False
        nb = ttk.Notebook(parent)
        nb.grid(row=0, column=0, sticky='nsew')
        self.nb = nb
        self.tab_frames = {}
        self.tab_names = {}
        for key, name in (('cal', '1. 보정'), ('crop', '2. 자르기'), ('adj', '3. 밝기·대비'), ('bar', '4. 스케일바'),
                          ('shp', '5. 도형'), ('exp', '6. 내보내기')):
            sf = ScrollFrame(nb, self.P)
            nb.add(sf, text=tr(name))
            self.tab_frames[key] = sf
            self.tab_names[key] = tr(name)
            sf.inner.columnconfigure(1, weight=1)
        nb.bind('<<NotebookTabChanged>>', self.on_tab_changed)
        self.build_cal(self.tab_frames['cal'].inner)
        self.build_crop(self.tab_frames['crop'].inner)
        self.build_adj(self.tab_frames['adj'].inner)
        self.build_bar(self.tab_frames['bar'].inner)
        self.build_shp(self.tab_frames['shp'].inner)
        self.build_exp(self.tab_frames['exp'].inner)

    def h2(self, f, text, r, small=None, top=10):
        fr = ttk.Frame(f)
        fr.grid(row=r, column=0, columnspan=2, sticky='ew', pady=(top, 4))
        ttk.Label(fr, text=tr(text), style='H.TLabel').pack(side='left')
        lb = ttk.Label(fr, text=tr(small) if small else '', style='Small.TLabel')
        lb.pack(side='left', padx=6)
        return lb

    def outlb(self, f, r):
        lb = ttk.Label(f, text='-', style='Out.TLabel', wraplength=330, justify='left')
        lb.grid(row=r, column=0, columnspan=2, sticky='ew', pady=4)
        return lb

    def build_cal(self, f):
        note(f, '이 이미지에만 적용됨.', 0)
        cb = tk.Frame(f, background=self.P['warnsoft'], padx=8, pady=8)
        cb.grid(row=1, column=0, columnspan=2, sticky='ew', pady=4)
        self.confirm_box = cb
        tk.Label(cb, text=tr('원본 스케일에 적힌 값을 확인하고, 다르면 수정.'), background=self.P['warnsoft'],
                 foreground=self.P['ink'], font=self.P['font'], wraplength=320, justify='left').pack(anchor='w')
        pr = tk.Frame(cb, background=self.P['warnsoft'])
        pr.pack(fill='x', pady=(6, 0))
        self.b_num(pr, 'cal.nm', 10, hold=True, confirm=True).pack(side='left')
        self.b_combo(pr, 'cal.unit', UNITS3, 5, hold=True).pack(side='left', padx=4)
        ttk.Button(pr, text=tr('확인 → 다음 이미지'), style='Pri.TButton', command=lambda: self.confirm_cur(True)).pack(side='left', padx=4)
        self.confirm_txt = tk.Label(cb, text='', background=self.P['warnsoft'], foreground=self.P['mute'], font=self.P['fonts'],
                                    wraplength=320, justify='left')
        self.confirm_txt.pack(anchor='w', pady=(4, 0))
        bf = ttk.Frame(f)
        bf.grid(row=2, column=0, columnspan=2, sticky='w', pady=4)
        self.detect_btn = ttk.Button(bf, text=tr('스케일 다시 감지'), command=self.redetect)
        self.detect_btn.pack(side='left')
        self.measure_btn = ttk.Button(bf, text=tr('드래그로 직접 측정'), command=self.toggle_measure)
        self.measure_btn.pack(side='left', padx=6)
        self.det_msg = ttk.Label(f, text='', style='Small.TLabel', wraplength=330, justify='left')
        self.det_msg.grid(row=3, column=0, columnspan=2, sticky='w', pady=(2, 6))
        r = row(f, '측정 길이', 4)
        self.b_num(r, 'cal.px', 12).pack(side='left')
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left', padx=4)
        r = row(f, '기존 스케일 값', 5)
        self.b_num(r, 'cal.nm', 12).pack(side='left')
        self.b_combo(r, 'cal.unit', UNITS3, 5).pack(side='left', padx=4)
        self.cal_out = self.outlb(f, 6)
        self.b_chk(f, 'opt.hlock', '측정 시 수평 고정').grid(row=7, column=0, columnspan=2, sticky='w', pady=4)
        self.meta_lb = ttk.Label(f, text='', style='Small.TLabel', wraplength=330, justify='left')
        self.meta_lb.grid(row=8, column=0, columnspan=2, sticky='w', pady=(6, 0))

    def toggle_measure(self):
        if self.mode == 'measure':
            return self.apply_mode('pan')
        self.set_mode('measure')
        self.zoom_scale()
        self.toast(tr('스케일 한쪽 끝에서 다른 끝까지 드래그'))

    def build_crop(self, f):
        self.crop_scope = note(f, '', 0)
        r = row(f, '길이 단위', 1)
        self.b_seg(r, 'opt.unit', [(v, t, None) for v, t in UNITS3]).pack(side='left')
        self.b_chk(f, 'crop.on', '자르기 사용').grid(row=2, column=0, columnspan=2, sticky='w', pady=4)
        r = row(f, '가로', 3)
        self.b_num(r, 'crop.wNm', 12).pack(side='left')
        self.u_w = ttk.Label(r, text='', style='Mute.TLabel')
        self.u_w.pack(side='left', padx=4)
        r = row(f, '세로', 4)
        self.crop_h = self.b_num(r, 'crop.hNm', 12)
        self.crop_h.pack(side='left')
        self.u_h = ttk.Label(r, text='', style='Mute.TLabel')
        self.u_h.pack(side='left', padx=4)
        self.b_chk(f, 'crop.square', '정사각형 (가로 = 세로)').grid(row=5, column=0, columnspan=2, sticky='w', pady=4)
        self.crop_out = self.outlb(f, 6)
        r = row(f, '이 이미지 중심 X, Y', 7)
        self.b_num(r, 'pos.x', 8).pack(side='left')
        self.b_num(r, 'pos.y', 8).pack(side='left', padx=4)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(f, '회전 (이 이미지만)', 8)
        self.b_num(r, 'rot.deg', 8).pack(side='left')
        ttk.Label(r, text=tr('° 시계방향'), style='Mute.TLabel').pack(side='left', padx=4)
        self.b_scale(f, 'rot.deg', -180, 180, 320, res=0.1).grid(row=9, column=0, columnspan=2, sticky='ew', pady=2)
        bf = ttk.Frame(f)
        bf.grid(row=10, column=0, columnspan=2, sticky='w', pady=4)
        for ico, d, tip in (('rotl', -90, '반시계 방향 90° 회전'), ('rotr', 90, '시계 방향 90° 회전'), ('zero', None, '회전 0°로 되돌림')):
            ttk.Button(bf, image=self.ic[ico], text=('90°' if d else '0°'), compound='left', style='Seg.TButton',
                       command=lambda d=d: self.rot_btn(d)).pack(side='left', padx=(0, 4))
        ttk.Button(bf, image=self.ic['center'], style='Ico.TButton', command=self.crop_center).pack(side='left', padx=(8, 0))
        self.rot_note = note(f, '', 11)
        r = row(f, '빈 곳 색', 12)
        self.b_seg(r, 'opt.fill', [('black', '검정', None), ('white', '흰색', None)]).pack(side='left')
        note(f, '회전하거나 자르기 영역이 원본보다 클 때 사진 밖의 빈 곳을 채우는 색.', 13)
        ttk.Separator(f).grid(row=14, column=0, columnspan=2, sticky='ew', pady=8)
        self.h2(f, '테두리', 15, '이 사진만', top=0)
        self.b_chk(f, 'bd.on', '테두리 넣기').grid(row=16, column=0, columnspan=2, sticky='w', pady=4)
        r = row(f, '두께 / 색', 17)
        self.b_num(r, 'bd.w', 7).pack(side='left')
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left', padx=4)
        self.b_color(r, 'bd.color').pack(side='left', padx=4)
        self.bd_all = ttk.Button(f, text=tr('모든 사진에 같은 테두리 적용'), command=self.bd_apply_all)
        self.bd_all.grid(row=18, column=0, columnspan=2, sticky='w', pady=4)
        note(f, '사진 가장자리 안쪽에 그림 (출력 크기는 그대로). 두께는 4. 스케일바의 “출력 크기에 비례” 설정을 따름.', 19)

    def rot_btn(self, d):
        it = self.cur()
        if not it:
            return
        it.r['deg'] = 0.0 if d is None else norm_deg(it.r['deg'] + d)
        self.sync()
        self.update()

    def crop_center(self):
        it = self.cur()
        if it:
            it.pos['x'], it.pos['y'] = it.w / 2, it.h / 2
            self.sync()
            self.update()

    def bd_apply_all(self):
        it = self.cur()
        if not it:
            return
        L = self.doc.sel_list()
        L = L if len(L) > 1 else self.doc.items
        for x in L:
            x.bd.update(it.bd)
        self.update()
        self.toast(tr('%d장에 같은 테두리 적용함') % len(L))

    def build_adj(self, f):
        note(f, '이 사진에만 적용됨. 비교할 사진에 같은 값을 쓰려면 아래 버튼 사용.', 0)
        for i, (k, name) in enumerate((('adj.b', '밝기'), ('adj.c', '대비'))):
            r = row(f, name, 1 + i)
            self.b_scale(r, k, -100, 100, 190, res=1).pack(side='left')
            self.b_num(r, k, 6).pack(side='left', padx=6)
        bf = ttk.Frame(f)
        bf.grid(row=3, column=0, columnspan=2, sticky='w', pady=6)
        ttk.Button(bf, text=tr('초기화'), command=self.adj_reset).pack(side='left')
        self.adj_all_btn = ttk.Button(bf, text=tr('모든 사진에 같은 값 적용'), command=self.adj_all)
        self.adj_all_btn.pack(side='left', padx=6)
        self.adj_note = note(f, '', 4, warn=True)

    def adj_reset(self):
        it = self.cur()
        if it:
            it.adj.update(b=0, c=0)
            self.sync()
            self.update()

    def adj_all(self):
        it = self.cur()
        if not it:
            return
        L = self.doc.sel_list()
        L = L if len(L) > 1 else self.doc.items
        for x in L:
            x.adj.update(it.adj)
        self.update()
        self.toast(tr('%d장에 같은 밝기·대비 적용함') % len(L))

    def build_bar(self, f):
        self.bar_scope = note(f, '', 0)
        self.b_chk(f, 'bar.show', '스케일바 넣기').grid(row=1, column=0, columnspan=2, sticky='w', pady=4)
        r = row(f, '표시', 2)
        self.b_seg(r, 'bar.mode', [('both', '막대+숫자', None), ('bar', '막대만', None), ('text', '숫자만', None)]).pack(side='left')
        subs = [('len', '길이'), ('pos', '위치'), ('label', '글씨'), ('size', '크기·형태'), ('bg', '배경 박스'), ('sh', '그림자')]
        sf = ttk.Frame(f)
        sf.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 6))
        self.sub_seg = Seg(sf, [(v, t, None) for v, t in subs[:3]], lambda v: self.set_tab('bar', v))
        self.sub_seg.pack(anchor='w')
        self.sub_seg2 = Seg(sf, [(v, t, None) for v, t in subs[3:]], lambda v: self.set_tab('bar', v))
        self.sub_seg2.pack(anchor='w', pady=(2, 0))
        self.subpanes = {}
        for v, _ in subs:
            p = ttk.Frame(f)
            p.columnconfigure(1, weight=1)
            self.subpanes[v] = p
        # 길이
        p = self.subpanes['len']
        r = row(p, '길이', 0)
        self.b_num(r, 'bar.nm', 12).pack(side='left')
        self.u_bar = ttk.Label(r, text='', style='Mute.TLabel')
        self.u_bar.pack(side='left', padx=4)
        self.bar_out = self.outlb(p, 1)
        # 위치
        p = self.subpanes['pos']
        r = row(p, '위치', 0)
        self.b_seg(r, 'bar.anchor', [('bl', '', self.ic['cbl']), ('br', '', self.ic['cbr']), ('tl', '', self.ic['ctl']),
                                     ('tr', '', self.ic['ctr']), ('custom', '직접', None)], style='Ico.TButton',
                   on_style='OnIco.TButton').pack(side='left')
        r = row(p, '가장자리 여백 X, Y', 1)
        self.b_num(r, 'bar.mx', 6).pack(side='left')
        self.b_num(r, 'bar.my', 6).pack(side='left', padx=4)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        note(p, '이 탭에서는 사진 위의 스케일바를 드래그해 위치를 옮길 수 있음 (방향키: 1 px).', 2)
        # 글씨
        p = self.subpanes['label']
        self.b_chk(p, 'label.show', '글씨 표시').grid(row=0, column=0, columnspan=2, sticky='w', pady=4)
        r = row(p, '글씨 위치', 1)
        self.b_seg(r, 'label.pos', [('above', '', self.ic['up']), ('below', '', self.ic['down']), ('left', '', self.ic['left']),
                                    ('right', '', self.ic['right'])], style='Ico.TButton', on_style='OnIco.TButton').pack(side='left')
        r = row(p, '내용', 2)
        self.b_text(r, 'label.text', 14).pack(side='left')
        self.b_combo(r, 'label.unit', UNITS3 + [('none', '없음')], 5).pack(side='left', padx=4)
        note(p, '비우면 자동 (숫자만 입력하면 단위가 붙음)', 3)
        r = row(p, '크기 / 간격', 4)
        self.b_num(r, 'label.size', 6).pack(side='left')
        self.b_num(r, 'label.gap', 6).pack(side='left', padx=4)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(p, '글꼴 / 색', 5)
        self.b_combo(r, 'label.font', [(x, x) for x in FONTS], 14).pack(side='left')
        self.b_color(r, 'label.color').pack(side='left', padx=6)
        self.b_chk(p, 'label.bold', '굵게').grid(row=6, column=0, columnspan=2, sticky='w', pady=4)
        # 크기·형태
        p = self.subpanes['size']
        r = row(p, '형태', 0)
        self.b_seg(r, 'bar.style', [('bar', '막대', None), ('ticks', '양끝 눈금', None), ('bracket', '위쪽 눈금', None)]).pack(side='left')
        r = row(p, '굵기 / 눈금 높이', 1)
        self.b_num(r, 'bar.thick', 6).pack(side='left')
        self.b_num(r, 'bar.tick', 6).pack(side='left', padx=4)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(p, '막대 색 / 외곽선', 2)
        self.b_color(r, 'bar.color').pack(side='left')
        self.b_num(r, 'bar.outline', 5).pack(side='left', padx=6)
        self.b_color(r, 'bar.outlineColor').pack(side='left')
        self.b_chk(p, 'opt.prop', '굵기·글씨·여백을 출력 크기에 비례 (배율이 달라도 같은 비율로 보임)').grid(row=3, column=0, columnspan=2, sticky='w', pady=4)
        self.prop_note = note(p, '', 4)
        ttk.Button(p, text=tr('기본 크기로'), command=self.auto_size).grid(row=5, column=0, columnspan=2, sticky='w', pady=4)
        # 배경 박스
        p = self.subpanes['bg']
        self.b_chk(p, 'bg.on', '배경 박스 사용').grid(row=0, column=0, columnspan=2, sticky='w', pady=4)
        r = row(p, '색 / 안쪽 여백', 1)
        self.b_color(r, 'bg.color').pack(side='left')
        self.b_num(r, 'bg.pad', 6).pack(side='left', padx=6)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(p, '불투명도', 2)
        self.b_scale(r, 'bg.alpha', 0, 1, 180, res=0.05).pack(side='left')
        # 그림자
        p = self.subpanes['sh']
        self.b_chk(p, 'bar.shOn', '그림자 사용 (막대·글씨)').grid(row=0, column=0, columnspan=2, sticky='w', pady=4)
        r = row(p, '색 / 흐림', 1)
        self.b_color(r, 'bar.shColor').pack(side='left')
        self.b_num(r, 'bar.shBlur', 6).pack(side='left', padx=6)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(p, '거리 X, Y', 2)
        self.b_num(r, 'bar.shDx', 6).pack(side='left')
        self.b_num(r, 'bar.shDy', 6).pack(side='left', padx=4)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(p, '불투명도', 3)
        self.b_scale(r, 'bar.shAlpha', 0, 1, 180, res=0.05).pack(side='left')
        note(p, '거리 X는 +가 오른쪽, Y는 +가 아래쪽. 흐림 0이면 선명한 그림자. 배경 박스에는 적용 안 됨.', 4)

    def show_sub(self):
        if not hasattr(self, 'subpanes'):
            return
        for v, p in self.subpanes.items():
            if v == self.sub:
                p.grid(row=4, column=0, columnspan=2, sticky='ew')
            else:
                p.grid_remove()
        self.sub_seg.set(self.sub)
        self.sub_seg2.set(self.sub)

    def auto_size(self):
        o = self.out_geom()
        sh = min(o['W'], o['H']) if o else 1000
        for k in SZ:
            a, b = k.split('.')
            if a not in D:
                continue
            t = self.tgt(a)
            if t is not None:
                t[b] = D[a][b] * (1 if self.S['opt']['prop'] else sh / 1000)
        self.sync()
        self.update()

    def build_shp(self, f):
        note(f, '사진 위에 화살표·네모·타원을 그림. 이 사진에만 들어가고, 저장 파일과 레이아웃에도 들어감.', 0)
        r = row(f, '도구', 1)
        self.shp_seg = Seg(r, [('select', '', self.ic['cursor']), ('arrow', '', self.ic['arrow']), ('rect', '', self.ic['rect']),
                               ('ellipse', '', self.ic['ellipse'])], self.set_shp_tool, style='Ico.TButton', on_style='OnIco.TButton')
        self.shp_seg.pack(side='left')
        r = row(f, '선 색 / 두께', 2)
        self.shp_color = ColorButton(r, self.P, lambda v: self.shp_set('color', v))
        self.shp_color.pack(side='left')
        self.shp_wvar = tk.StringVar()
        e = ttk.Entry(r, textvariable=self.shp_wvar, width=6)
        e.pack(side='left', padx=6)

        def onw(*a):
            if self._syncing:
                return
            try:
                v = float(self.shp_wvar.get())
            except ValueError:
                return
            if v > 0:
                self.shp_set('w', v)
        self.shp_wvar.trace_add('write', onw)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        P = self.P
        r = row(f, '선 모양', 3)
        self.pick_ds = PickMenu(r, [(v, t, _pick_img(P, 'ds', v)) for v, t in (('solid', '실선'), ('dash', '파선'), ('dot', '점선'))],
                                lambda v: self.shp_set('ds', v), cols=0)
        self.pick_ds.pack(side='left')
        self.arrow_opts = ttk.Frame(f)
        self.arrow_opts.grid(row=4, column=0, columnspan=2, sticky='ew')
        self.arrow_opts.columnconfigure(1, weight=1)
        r = row(self.arrow_opts, '시작 머리', 0)
        self.pick_hs = PickMenu(r, [(v, t, _pick_img(P, 'h', (v, -1, 'mm'), 40)) for v, t in HEADS], lambda v: self.shp_set('hs', v))
        self.pick_hs.pack(side='left')
        r = row(self.arrow_opts, '끝 머리', 1)
        self.pick_he = PickMenu(r, [(v, t, _pick_img(P, 'h', (v, 1, 'mm'), 40)) for v, t in HEADS], lambda v: self.shp_set('he', v))
        self.pick_he.pack(side='left')
        r = row(self.arrow_opts, '머리 크기', 2)
        hz_opts = [(w + l, '머리 폭 %s · 길이 %s' % (SZN[w], SZN[l]), _pick_img(P, 'h', ('tri', 1, w + l), 40))
                   for w in 'sml' for l in 'sml']
        self.pick_hz = PickMenu(r, hz_opts, lambda v: self.shp_set('hz', v))
        self.pick_hz.pack(side='left')
        bf = ttk.Frame(f)
        bf.grid(row=5, column=0, columnspan=2, sticky='w', pady=6)
        self.shp_del_btn = ttk.Button(bf, image=self.ic['trash'], style='Ico.TButton', command=self.shp_delete)
        self.shp_del_btn.pack(side='left')
        self.shp_clear_btn = ttk.Button(bf, text=tr('이 사진 도형 모두 삭제'), command=self.shp_clear)
        self.shp_clear_btn.pack(side='left', padx=6)
        self.shp_out = self.outlb(f, 6)
        note(f, '끌어서 그림 (Shift: 화살표는 45° 단위, 네모·타원은 정사각형·원). 선택 도구로 도형을 누르면 고르고, 끌면 이동, 끝점·모서리 점을 끌면 크기 조절. Delete: 삭제, Esc: 선택 해제. 선 두께는 이 사진의 출력 크기 기준 px임.', 7)

    def set_shp_tool(self, v):
        self.shp_tool = v
        if v != 'select':
            self.shp_sel = -1
        self.shp_ui()
        self.render()

    def shp_set(self, k, v):
        it = self.cur()
        sh = it.shapes[self.shp_sel] if it and 0 <= self.shp_sel < len(it.shapes) else None
        if sh and (sh['t'] == 'arrow' or k not in ('hs', 'he', 'hz')):
            sh[k] = v
            self.update()
        self.S['shp'][k] = v
        self.schedule_commit()
        self.shp_ui()
        self.render()

    def shp_clear(self):
        it = self.cur()
        if not it or not it.shapes:
            return
        it.shapes = []
        self.shp_sel = -1
        self.shp_ui()
        self.update()
        self.commit()

    def shp_ui(self):
        if not hasattr(self, 'shp_seg'):
            return
        it = self.cur()
        sh = it.shapes[self.shp_sel] if it and 0 <= self.shp_sel < len(it.shapes) else None
        src = sh or self.S['shp']
        self.shp_seg.set(self.shp_tool)
        self._syncing = True
        try:
            self.shp_color.set(src['color'])
            if self.root.focus_get() is not None and str(self.root.focus_get()).endswith('entry') and False:
                pass
            self.shp_wvar.set(fmt(src['w'], 2))
        finally:
            self._syncing = False
        is_a = sh['t'] == 'arrow' if sh else self.shp_tool in ('arrow', 'select')
        if is_a:
            self.arrow_opts.grid()
        else:
            self.arrow_opts.grid_remove()
        A = sh if sh and sh['t'] == 'arrow' else self.S['shp']
        self.pick_hs.set(A.get('hs') or 'none')
        self.pick_he.set(A.get('he') or 'none')
        self.pick_hz.set(hz_w(A.get('hz')) + hz_l(A.get('hz')))
        self.pick_ds.set(src.get('ds') or 'solid')
        self.shp_del_btn.state(['!disabled'] if sh else ['disabled'])
        self.shp_clear_btn.state(['!disabled'] if it and it.shapes else ['disabled'])
        n = len(it.shapes) if it else 0
        nm = {'arrow': '화살표', 'rect': '네모', 'ellipse': '타원'}
        self.shp_out.configure(text=((tr('이 사진의 도형 %d개') % n + (' · ' + tr('고른 도형') + ': ' + tr(nm[sh['t']]) if sh else ' · ' + tr('선택 도구로 눌러서 고름')))
                                     if n else tr('도형 없음. 도구를 고르고 사진 위에서 끌어서 그림.')))

    def build_exp(self, f):
        self.h2(f, '해상도 (화소수)', 0, '모든 이미지 공통', top=2)
        self.res_var = tk.IntVar()

        def on_res(v):
            if self._syncing:
                return
            i = int(round(float(v)))
            self.res_var.set(i)
            if self.S['exp']['target'] != STOPS[i]:
                self.S['exp']['target'] = STOPS[i]
                self.sync()
                self.update()
        ttk.Scale(f, from_=0, to=len(STOPS) - 1, orient='horizontal', variable=self.res_var, command=on_res).grid(
            row=1, column=0, columnspan=2, sticky='ew')
        tf = ttk.Frame(f)
        tf.grid(row=2, column=0, columnspan=2, sticky='ew')
        for i, t in enumerate(STOPS):
            tf.columnconfigure(i, weight=1)
            ttk.Label(tf, text=(tr('원본') if not t else ('%gk' % (t / 1000))), style='Small.TLabel').grid(row=0, column=i)
        self.res_out = self.outlb(f, 3)
        r = row(f, '확대 방식', 4)
        self.b_seg(r, 'exp.interp', [('smooth', '부드럽게 (bicubic)', None), ('nearest', '픽셀 복제 (nearest)', None)]).pack(side='left')
        self.b_chk(f, 'exp.snap', '가장 가까운 정수배로 맞춤 (픽셀 복제와 함께 쓰면 무손실 확대)').grid(row=5, column=0, columnspan=2, sticky='w', pady=4)
        self.res_note = note(f, '', 6)
        r = row(f, 'DPI 정보', 7)
        self.b_num(r, 'exp.dpi', 7).pack(side='left')
        ttk.Label(r, text='dpi', style='Mute.TLabel').pack(side='left', padx=4)
        self.h2(f, '파일 형식', 8)
        r = ttk.Frame(f)
        r.grid(row=9, column=0, columnspan=2, sticky='w')
        self.b_seg(r, 'exp.fmt', [('png', 'PNG', None), ('tiff', 'TIFF', None), ('jpeg', 'JPEG', None)]).pack(side='left')
        self.jpg_row = row(f, 'JPEG 품질', 10)
        self.b_scale(self.jpg_row, 'exp.jpgQ', 0.8, 1.0, 160, res=0.01).pack(side='left')
        self.jpg_txt = ttk.Label(self.jpg_row, text='', style='Mute.TLabel')
        self.jpg_txt.pack(side='left', padx=6)
        self.jpg_lab = self.jpg_row.master.grid_slaves(row=10, column=0)[0]
        self.tif_row = row(f, 'TIFF 압축', 11)
        self.b_seg(self.tif_row, 'exp.tcomp', [('none', '압축 안 함', None), ('lzw', 'LZW', None), ('deflate', 'Deflate', None)]).pack(side='left')
        self.tif_lab = self.tif_row.master.grid_slaves(row=11, column=0)[0]
        self.fmt_note = note(f, '', 12)
        r = row(f, '저장 폴더', 13)
        self.out_dir_var = tk.StringVar()
        ttk.Entry(r, textvariable=self.out_dir_var, state='readonly', width=22).pack(side='left', fill='x', expand=True)
        ttk.Button(r, text=tr('선택'), command=self.pick_out_dir).pack(side='left', padx=4)
        self.exp_out = self.outlb(f, 14)
        bf = ttk.Frame(f)
        bf.grid(row=15, column=0, columnspan=2, sticky='w', pady=6)
        self.save_all_btn = ttk.Button(bf, text=tr('전체 저장'), style='Pri.TButton', command=self.save_all)
        self.save_all_btn.pack(side='left')
        self.save_btn = ttk.Button(bf, text=tr('이 이미지만 저장'), command=self.save_one)
        self.save_btn.pack(side='left', padx=6)
        self.lay_save_btn = ttk.Button(bf, text=tr('레이아웃 저장'), command=self.save_layout)
        self.lay_save_btn.pack(side='left')
        note(f, '전체 저장은 보정된 사진을 모두 저장하고, 저장 폴더에 scale_info.tsv(배율·자르기 정보)를 함께 만듦.', 16)

    # ---------- 그룹 (왼쪽 아래)
    def build_groups(self, lf):
        gb = ttk.Frame(lf)
        gb.grid(row=2, column=0, sticky='ew', pady=(8, 0))
        gb.columnconfigure(0, weight=1)
        hf = ttk.Frame(gb)
        hf.grid(row=0, column=0, columnspan=3, sticky='ew')
        ttk.Label(hf, text=tr('그룹'), style='H.TLabel').pack(side='left')
        self.grp_hint = ttk.Label(hf, text=tr('자르기 크기·스케일바 공유'), style='Small.TLabel')
        self.grp_hint.pack(side='left', padx=6)
        self.grp_sel = ttk.Combobox(gb, state='readonly', width=24)
        self.grp_sel.grid(row=1, column=0, columnspan=3, sticky='ew', pady=3)
        self.grp_sel.bind('<<ComboboxSelected>>', self.on_grp_sel)
        self.grp_name = tk.StringVar()
        e = ttk.Entry(gb, textvariable=self.grp_name)
        e.grid(row=2, column=0, sticky='ew')
        self.grp_name_entry = e
        self.grp_name.trace_add('write', self.on_grp_name)
        self.grp_new = ttk.Button(gb, image=self.ic['plus'], style='Ico.TButton', command=self.on_grp_new)
        self.grp_new.grid(row=2, column=1, padx=2)
        self.grp_del = ttk.Button(gb, image=self.ic['trash'], style='Ico.TButton', command=self.on_grp_del)
        self.grp_del.grid(row=2, column=2)

    def render_groups(self):
        if not hasattr(self, 'grp_sel'):
            return
        doc = self.doc
        it = self.cur()
        g = doc.G(it)
        L = doc.sel_list()
        mixed = len(set(doc.grp(x)['id'] for x in L)) > 1
        vals = []
        self._grp_ids = []
        if mixed:
            vals.append(tr('선택한 %d장: 여러 그룹 (옮길 그룹 선택)') % len(L))
            self._grp_ids.append(None)
        for x in doc.groups:
            vals.append('%s (%s)' % (x['name'], tr('%d장') % sum(1 for i in doc.items if doc.grp(i) is x)))
            self._grp_ids.append(x['id'])
        self.grp_sel.configure(values=vals)
        self.grp_sel.current(0 if mixed else self._grp_ids.index(g['id']))
        if self.root.focus_get() is not self.grp_name_entry:
            self._syncing = True
            self.grp_name.set(g['name'])
            self._syncing = False
        self.bd_all.configure(text=tr('선택한 %d장에 같은 테두리 적용') % len(L) if len(L) > 1 else tr('모든 사진에 같은 테두리 적용'))
        self.adj_all_btn.configure(text=tr('선택한 %d장에 같은 값 적용') % len(L) if len(L) > 1 else tr('모든 사진에 같은 값 적용'))
        self.grp_hint.configure(text=tr('선택한 %d장에 적용') % len(L) if len(L) > 1 else tr('자르기 크기·스케일바 공유'))
        st = ['!disabled'] if it else ['disabled']
        self.grp_sel.state(['!disabled', 'readonly'] if it else ['disabled'])
        self.grp_new.state(st)
        self.grp_del.state(['!disabled'] if it and len(doc.groups) > 1 else ['disabled'])
        self.crop_scope.configure(text=tr('자르기 크기는 “%s” 그룹 사진에 공통이고, 위치와 회전은 사진마다 따로 저장됨.') % g['name'])
        n = sum(1 for i in doc.items if doc.grp(i) is g)
        self.bar_scope.configure(text=tr('“%s” 그룹 사진(%d장)에 공통으로 적용됨.') % (g['name'], n))

    def on_grp_sel(self, e=None):
        i = self.grp_sel.current()
        gid = self._grp_ids[i] if 0 <= i < len(self._grp_ids) else None
        if gid is None:
            return
        for x in self.doc.sel_list():
            x.gid = gid
        self.sync()
        self.update()

    def on_grp_name(self, *a):
        if self._syncing:
            return
        g = self.G()
        g['name'] = self.grp_name.get().strip() or g['name']
        self.render_groups()
        self.list.redraw()
        self.schedule_commit()

    def on_grp_new(self):
        n = len(self.doc.groups) + 1
        g = self.doc.new_group(tr('그룹') + ' %d' % n)
        for x in self.doc.sel_list():
            x.gid = g['id']
        self.sync()
        self.update()
        self.grp_name_entry.focus_set()
        self.grp_name_entry.select_range(0, 'end')

    def on_grp_del(self):
        g = self.G()
        self.doc.del_group(g)
        self.sync()
        self.update()

    # ================================================================ 화면 값 맞추기
    def sync(self):
        if not hasattr(self, 'binds'):
            return
        self._syncing = True
        try:
            foc = self.root.focus_get()
            for b in self.binds:
                k = b['k']
                v = self.getK(k)
                w = b['w']
                kind = b['kind']
                if kind == 'seg':
                    w.set(v)
                    continue
                if w is foc:
                    continue
                if kind == 'num':
                    b['var'].set(self.disp(k, v) if v is not None else '')
                elif kind == 'text':
                    b['var'].set(v or '')
                elif kind == 'chk':
                    b['var'].set(bool(v))
                elif kind == 'combo':
                    vals = [o[0] for o in b['opts']]
                    if v in vals:
                        w.current(vals.index(v))
                    else:
                        w.set('')
                elif kind == 'color':
                    w.set(v or '#000000')
                elif kind == 'scale':
                    b['var'].set(float(v or 0))
            self.res_var.set(STOPS.index(self.S['exp']['target']) if self.S['exp']['target'] in STOPS else 0)
            self.out_dir_var.set(self.ui.get('outDir') or tr('처음 저장할 때 선택'))
        finally:
            self._syncing = False
        u = UNIT_LABEL[self.S['opt']['unit']]
        self.u_w.configure(text=u)
        self.u_h.configure(text=u)
        self.u_bar.configure(text=u)
        self.crop_h.state(['disabled'] if self.G()['crop']['square'] else ['!disabled'])
        self.measure_btn.configure(text=tr('측정 중 (Esc: 끝내기)') if self.mode == 'measure' else tr('드래그로 직접 측정'),
                                   style='On.TButton' if self.mode == 'measure' else 'TButton')
        self.show_seg.set(self.show)
        fmt_ = self.S['exp']['fmt']
        for wdg, on in ((self.jpg_row, fmt_ == 'jpeg'), (self.jpg_lab, fmt_ == 'jpeg'), (self.tif_row, fmt_ == 'tiff'),
                        (self.tif_lab, fmt_ == 'tiff')):
            wdg.grid() if on else wdg.grid_remove()
        self.shp_ui()
        if self.lay_on:
            self.sync_lay()

    def update_texts(self):
        it = self.cur()
        q = nmpp(it)
        S = self.S
        dis = ['disabled'] if not it else ['!disabled']
        for b in (self.detect_btn, self.measure_btn, self.save_btn):
            b.state(dis)
        self.save_all_btn.state(['!disabled'] if self.doc.items else ['disabled'])
        self.lay_save_btn.state(['!disabled'] if self.lay_items() else ['disabled'])
        cal_need = it is not None and not (it.ok and q)
        self.nb.tab(self.tab_frames['cal'], text=self.tab_names['cal'] + (' ●' if cal_need else ''))
        if not it:
            for lb in (self.cal_out, self.crop_out, self.bar_out, self.exp_out, self.res_out):
                lb.configure(text='-')
            self.det_msg.configure(text='')
            self.confirm_box.grid_remove()
            self.meta_lb.configure(text='')
            return
        self.det_msg.configure(text=msg_text(it).strip(), style='Warn.TLabel' if it.msgWarn else 'Small.TLabel')
        prev = next((x for x in reversed(self.doc.items[:self.doc.ci]) if nmpp(x)), None)
        diff = ''
        if prev and q and abs(it.cal['px'] - prev.cal['px']) / prev.cal['px'] > 0.02:
            diff = ' ' + tr('이전 이미지와 스케일 길이가 다름 (%s → %s px). 배율이나 스케일 값이 다를 수 있음.') % (fmt(prev.cal['px'], 1), fmt(it.cal['px'], 1))
        if it.ok or not q:
            self.confirm_box.grid_remove()
        else:
            self.confirm_box.grid()
        self.confirm_txt.configure(text=tr('Enter를 눌러도 확인됨.') + diff)
        u = S['opt']['unit']
        ul = UNIT_LABEL[u]
        cu = {'um': ' µm', 'mm': ' mm'}.get(it.cal['unit'], ' nm')
        if q:
            self.cal_out.configure(text='1 px = %s %s\n1 %s = %s px · %s %s px = %s%s' % (
                fmt(nm_to(q, u), 6), ul, ul, fmt(1 / nm_to(q, u), 4), tr('기준'), fmt(it.cal['px'], 2), fmt(it.cal['nm'], 4), cu),
                style='Out.TLabel')
        else:
            self.cal_out.configure(text=tr('기존 스케일바의 px 길이와 값을 입력하면 계산됨.'), style='OutWarn.TLabel')
        src = it.src
        mt = ''
        if it.meta:
            from .imgsrc import META_LABEL
            mt = tr('메타데이터') + ': ' + tr(META_LABEL.get(it.meta.get('src'), '')) + ' · ' + fmt(it.meta['pixelNm'], 4) + ' nm/px'
        self.meta_lb.configure(text=mt + ('\n' if mt else '') + tr('읽기 방식') + ': ' + {'raw': tr('비압축 직접 읽기'), 'file': tr('일반'), 'cache': tr('빠른 읽기 캐시')}.get(src.kind, src.kind))
        r = self.crop_rect(it)
        C = self.G()['crop']
        if not q:
            self.crop_out.configure(text=tr('보정 후 사용 가능.'), style='OutWarn.TLabel')
        elif not C['on']:
            self.crop_out.configure(text=tr('자르기 안 함: 전체') + ' %d × %d px (%s × %s %s)' % (it.w, it.h, fmt(nm_to(it.w * q, u), 2), fmt(nm_to(it.h * q, u), 2), ul), style='Out.TLabel')
        else:
            t = tr('이 이미지') + ': %d × %d px = %s %s × %s %s' % (r['w'], r['h'], tr('실제'), fmt(nm_to(r['w'] * q, u), 2), fmt(nm_to(r['h'] * q, u), 2), ul)
            if r['deg']:
                t += ' · ' + tr('회전') + ' ' + fmt(r['deg'], 1) + '°'
            warn = False
            if r['clipped']:
                t += '\n' + tr('원본보다 커서 원본 크기로 제한됨') + ' (%s %s × %s %s).' % (tr('최대'), fmt(nm_to(it.w * q, u), 2), fmt(nm_to(it.h * q, u), 2), ul)
                warn = True
            if r['out']:
                t += '\n' + tr('회전된 자르기 영역이 원본 밖으로 나감. 빈 곳은 “빈 곳 색”으로 채워지므로 자르기 크기를 줄이거나 각도 조정 필요.')
                warn = True
            self.crop_out.configure(text=t, style='OutWarn.TLabel' if warn else 'Out.TLabel')
        dg = norm_deg(it.r['deg'])
        self.rot_note.configure(text='' if not dg else tr('90° 단위 회전: 픽셀을 그대로 옮기므로 보간 없음(무손실).' if dg % 90 == 0 else
                                                       '임의 각도 회전: 픽셀값을 보간으로 다시 계산함. 회전해도 nm/px는 그대로라 스케일바는 정확함.'),
                                style='Warn.TLabel' if dg and dg % 90 else 'Small.TLabel')
        o = self.out_geom(it)
        B = self.G()['bar']
        L = geom.bar_px(B, o['q'])
        if B.get('show') is False:
            self.bar_out.configure(text=tr('스케일바 없음: “%s” 그룹 사진은 스케일바 없이 저장됨.') % self.G()['name'], style='Out.TLabel')
        elif not L:
            self.bar_out.configure(text=tr('보정 후 계산됨.'), style='OutWarn.TLabel')
        else:
            real = L * o['q']
            err = (real - B['nm']) / B['nm'] * 100
            gb = geom.layout_bar(o['W'], o['H'], o['q'], self.G(), S)
            t = '%s: %d px = %s %s\n%s %s %s (%s %s%s%%)' % (tr('출력 이미지에서'), L, fmt(nm_to(B['nm'], u), 4), ul,
                                                         tr('정수 px 반올림 후 실제'), fmt(nm_to(real, u), 4), ul, tr('오차'),
                                                         '+' if err >= 0 else '', fmt(err, 3))
            if gb and gb['over']:
                t += '\n' + tr('스케일바가 출력 이미지보다 큼.')
            self.bar_out.configure(text=t, style='OutWarn.TLabel' if gb and gb['over'] else 'Out.TLabel')
        self.prop_note.configure(text=tr('위 px 값은 현재 이미지의 출력(짧은 변 %d px) 기준임. 출력 크기가 다른 이미지에는 같은 비율로 자동 조정됨.') % min(o['W'], o['H'])
                                 if S['opt']['prop'] else tr('모든 이미지에 같은 px 값이 그대로 적용됨.'))
        self.update_exp(o)
        n_ok = sum(1 for x in self.doc.items if nmpp(x) and x.ok)
        n_cal = sum(1 for x in self.doc.items if nmpp(x))
        n = len(self.doc.items)
        t = ''
        if q:
            t = '%s: %d × %d px (%s) · %s × %s %s · %s\n' % (tr('이 이미지'), o['W'], o['H'], S['exp']['fmt'].upper(),
                                                         fmt(nm_to(r['w'] * q, u), 2), fmt(nm_to(r['h'] * q, u), 2), ul,
                                                         tr('스케일바 없음') if B.get('show') is False else tr('스케일바') + ' %d px' % L)
        t += tr('전체 %d장 · 보정됨 %d · 확인됨 %d') % (n, n_cal, n_ok)
        warn = False
        if n_cal < n:
            t += '\n' + tr('보정 안 된 %d장은 저장에서 빠짐.') % (n - n_cal)
            warn = True
        if n_ok < n_cal:
            t += '\n' + tr('스케일 값 확인 안 된 이미지 %d장') % (n_cal - n_ok)
            warn = True
        self.exp_out.configure(text=t, style='OutWarn.TLabel' if warn else 'Out.TLabel')
        a = it.adj
        on = a.get('b') or a.get('c')
        self.adj_note.configure(text=tr('저장할 때 픽셀값이 바뀜(원본과 다름). 사진 전체에 같은 선형 변환을 적용함. 비교하는 사진끼리는 같은 값 사용 권장.') if on else '')

    def update_exp(self, o):
        S = self.S
        it = self.cur()
        q = nmpp(it)
        r = o['r']
        dpi = S['exp']['dpi'] or 300
        cm = lambda px: fmt(px / dpi * 2.54, 1)
        tgt = S['exp']['target']
        u = S['opt']['unit']
        t = ('%d px' % tgt if tgt else tr('원본')) + (' ' + tr('추천') if tgt == REC else '') + \
            (' (' + tr('긴 변 기준') + ')' if tgt else ' (' + tr('보간 없음') + ')')
        t += '\n%s: %d × %d → %d × %d px (×%s)\n' % (tr('이 이미지'), r['w'], r['h'], o['W'], o['H'], fmt(o['f'], 2))
        t += tr('%d dpi로 인쇄하면 %s × %s cm') % (dpi, cm(o['W']), cm(o['H']))
        if q:
            t += ' · %s 1 px = %s %s' % (tr('출력'), fmt(nm_to(o['q'], u), 6), UNIT_LABEL[u])
        self.res_out.configure(text=t)
        near = max(2, js_round(o['f']))
        w = False
        if o['f'] == 1:
            n = '원본 해상도: 원본 픽셀을 그대로 사용 (보간 없음, 무손실).'
            if it.adj.get('b') or it.adj.get('c'):
                n += ' 단, 이 사진은 밝기·대비가 적용되어 픽셀값이 바뀜.'
                w = True
            n = tr(n)
        elif o['f'] < 1:
            n = tr('원본보다 작게 축소되어 세부 정보가 줄어듦. 원본이나 더 큰 값 권장.')
            w = True
        elif S['exp']['interp'] == 'nearest':
            if abs(o['f'] - round(o['f'])) < 1e-9 and not r['deg'] % 90:
                n = tr('정수배(×%d) 픽셀 복제: 각 픽셀을 그대로 늘려 원본 값이 바뀌지 않음 (무손실 확대).') % js_round(o['f'])
            else:
                n = tr('×%s는 정수배가 아니라 픽셀이 고르지 않게 복제됨. “정수배로 맞춤”을 켜거나 “부드럽게” 사용 권장 (이 이미지는 ×%d = %d px).') % (fmt(o['f'], 2), near, max(r['w'], r['h']) * near)
                w = True
        else:
            n = tr('부드럽게 확대: 화소수는 늘지만 원본에 없던 세부 구조가 생기지는 않음(보간). 저널의 해상도 요건을 맞추는 용도임. 스케일바와 글씨는 출력 해상도에서 새로 그려 선명함.')
        self.res_note.configure(text=n, style='Warn.TLabel' if w else 'Small.TLabel')
        self.jpg_txt.configure(text='%d%%' % round(S['exp']['jpgQ'] * 100))
        fm = S['exp']['fmt']
        self.fmt_note.configure(text=tr({'png': 'PNG: 무손실 압축. 화질 손실이 없고 대부분의 프로그램에서 열림. 아주 큰 사진은 저장이 느림.',
                                         'tiff': 'TIFF: 무손실. 16-bit 사진은 16-bit 그대로 저장됨. 배율(µm/px)이 파일 설명에 기록되어 이 프로그램으로 다시 열면 자동 보정됨.',
                                         'jpeg': 'JPEG: 손실 압축이라 저장할 때 화질이 떨어짐. 데이터 분석·투고용으로는 PNG나 TIFF 권장.'}[fm]),
                                style='Warn.TLabel' if fm == 'jpeg' else 'Small.TLabel')
