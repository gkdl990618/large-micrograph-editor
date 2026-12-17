"""대용량 현미경 사진 편집기 - 메인 창 (사진 목록 · 작업 화면 · 설정 탭)"""
import os
import math
import time
import copy
import queue
import threading

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np
import skia

from .util import clamp, fmt, norm_deg, js_round, config_dir, load_json, save_json, log_exc, app_version, \
    safe_name, unique_path, fmt_len, UNIT_LABEL, nm_to
from .i18n import tr, set_lang
from . import theme, imgsrc, detect, geom, draw, pixels
from .model import Doc, Item, nmpp, D, PER, apply_proj_item
from .imglist import ImageList
from .widgets import Seg
from .panels import PanelsMixin
from .layoutui import LayoutMixin
from .dialogs import DialogsMixin

try:
    from tkinterdnd2 import DND_FILES
    DND_OK = True
except Exception:
    DND_FILES = None
    DND_OK = False

ACC = '#58c3d3'
TIPS = {
    'pan': '자르기 상자 안 드래그: 자르기 위치 이동 · 바깥 드래그: 이미지 이동 · 휠: 마우스 위치 기준 확대/축소 · 자르기 상자 테두리·꼭짓점 드래그: 크기 조절',
    'measure': '기존 스케일 한쪽 끝에서 다른 끝까지 드래그 · 방향키로 끝점 1 px 조정',
    'crop': '모서리·꼭짓점 드래그: 크기 조절 · 상자 드래그: 이동 · 위쪽 동그라미 드래그: 회전 (Shift: 15° 단위) · 방향키: 1 px 이동 · Q/E: 0.1° 회전 (Shift: 1°)',
    'bar': '스케일바를 직접 끌어 위치 조정 (자르기 영역 안) · 자르기 상자 안 드래그: 자르기 위치 이동 · 방향키 1 px 이동',
    'shp': '끌어서 도형 그리기 · 선택 도구: 누르면 고르기, 끌면 이동 (빈 곳을 끌면 자르기 위치 이동) · Delete: 삭제',
}


class ViewWorker:
    """화면용 고화질 영역을 백그라운드에서 계산 (가장 최근 요청만 처리)"""

    def __init__(self, q):
        self.q = q
        self.req = None
        self.cv = threading.Condition()
        t = threading.Thread(target=self.run, daemon=True)
        t.start()

    def submit(self, kind, key, fn):
        with self.cv:
            self.req = (kind, key, fn)
            self.cv.notify()

    def run(self):
        while True:
            with self.cv:
                while self.req is None:
                    self.cv.wait()
                kind, key, fn = self.req
                self.req = None
            try:
                res = fn()
                self.q.put(('hq', kind, key, res))
            except Exception:
                log_exc('view worker')


class App(PanelsMixin, LayoutMixin, DialogsMixin):
    def __init__(self, root, paths=None):
        self.root = root
        self.cfg = config_dir()
        self.ui = {'lang': 'ko', 'theme': 'auto', 'outDir': '', 'lastDir': '', 'geom': ''}
        if self.cfg:
            self.ui.update(load_json(os.path.join(self.cfg, 'ui.json'), {}) or {})
        saved = load_json(os.path.join(self.cfg, 'settings.json'), None) if self.cfg else None
        self.doc = Doc(saved)
        if saved and isinstance(saved.get('last'), dict):
            self.doc.lastNm = saved['last'].get('nm', 200.0)
            self.doc.lastUnit = saved['last'].get('unit', 'um')
        self.registry = {}
        self.present_win = None
        self.q = queue.Queue()
        self.worker = ViewWorker(self.q)
        self.show, self.mode, self.tab, self.sub = 'edit', 'pan', 'cal', 'len'
        self.shp_tool, self.shp_sel = 'select', -1
        self.drag = None
        self.space = False
        self.V = {'s': 1.0, 'tx': 0.0, 'ty': 0.0}
        self.hq = {}
        self.proxy_imgs = {}
        self.busy = 0
        self.load_q = []
        self.loading = False
        self.pending_proj = None
        self.arm_all = 0
        self.del_ctx = None
        self.lay_on = False
        self._render_pending = False
        self._commit_job = None
        self._save_job = None
        self._hq_job = None
        self._last_pt = 0
        self.mm_rect = None
        self.saving = False
        set_lang(self.ui['lang'])
        if self.ui.get('geom'):
            try:
                root.geometry(self.ui['geom'])
            except tk.TclError:
                root.geometry('1500x940')
        else:
            root.geometry('1500x940')
        root.minsize(1180, 720)
        self.build_all()
        root.protocol('WM_DELETE_WINDOW', self.on_close)
        root.after(40, self.poll)
        if paths:
            root.after(200, lambda: self.load_files(paths))

    # ================================================================ 화면 만들기
    def build_all(self):
        if getattr(self, '_toast_job', None):
            try:
                self.root.after_cancel(self._toast_job)
            except Exception:
                pass
            self._toast_job = None
        for w in self.root.winfo_children():
            w.destroy()
        self.P = theme.apply(self.root, self.ui['theme'])
        P = self.P
        self.ic = {n: theme.icon(n, P['mute'], 18) for n in theme.ICO}
        self.ics = {n: theme.icon(n, P['stmute'], 18) for n in ('undo', 'redo', 'fit', 'one', 'minus', 'plus', 'play')}
        self.ic_acc = {n: theme.icon(n, P['acc'], 18) for n in ('cursor', 'arrow', 'rect', 'ellipse')}
        v, d = app_version()
        self.root.title(tr('대용량 현미경 사진 편집기') + ('' if self.ui['lang'] in ('ko', 'en') else ' (Large Micrograph Editor)'))
        r = self.root
        r.columnconfigure(0, weight=1)
        r.rowconfigure(1, weight=1)
        # ---------- 머리줄
        hd = ttk.Frame(r, padding=(8, 6))
        hd.grid(row=0, column=0, sticky='ew')
        ttk.Button(hd, image=self.ic['gear'], style='Ico.TButton', command=self.open_settings).pack(side='left')
        ttk.Label(hd, text=tr('대용량 현미경 사진 편집기'), style='Title.TLabel').pack(side='left', padx=(8, 4))
        ttk.Label(hd, text=('v' + v if v[:1].isdigit() else v), style='Small.TLabel').pack(side='left', padx=(0, 10))
        self.fname = ttk.Label(hd, style='Mute.TLabel')
        self.fname.pack(side='left', fill='x', expand=True)
        self.btn_add = ttk.Button(hd, text=tr('사진 추가'), style='Pri.TButton', command=self.add_dialog)
        self.btn_add.pack(side='right', padx=(6, 0))
        ttk.Button(hd, text=tr('폴더 열기'), command=self.open_folder).pack(side='right', padx=(6, 0))
        self.lay_btn = ttk.Button(hd, text=tr('레이아웃 닫기' if self.lay_on else '레이아웃 편집'),
                                  style='On.TButton' if self.lay_on else 'TButton', command=self.toggle_layout)
        self.lay_btn.pack(side='right', padx=(6, 0))
        ttk.Button(hd, text=tr('발표 모드'), command=self.open_present).pack(side='right', padx=(6, 0))
        ttk.Button(hd, text=tr('작업 저장'), command=self.proj_save).pack(side='right', padx=(6, 0))
        ttk.Button(hd, text=tr('작업 열기'), command=self.proj_open).pack(side='right', padx=(6, 0))
        ttk.Separator(r).grid(row=0, column=0, sticky='sew')
        # ---------- 본문
        body = ttk.Frame(r, style='Bg.TFrame')
        body.grid(row=1, column=0, sticky='nsew')
        body.rowconfigure(0, weight=1)
        body.columnconfigure(2, weight=1)
        self.body = body
        # 왼쪽: 이미지 목록 + 그룹
        lf = ttk.Frame(body, padding=(8, 6, 6, 6), width=280)
        lf.grid(row=0, column=0, sticky='ns')
        lf.grid_propagate(False)
        lf.rowconfigure(1, weight=1)
        lf.columnconfigure(0, weight=1)
        self.lst_frame = lf
        h = ttk.Frame(lf)
        h.grid(row=0, column=0, sticky='ew', pady=(0, 4))
        ttk.Label(h, text=tr('이미지'), style='H.TLabel').pack(side='left')
        self.list_count = ttk.Label(h, style='Small.TLabel')
        self.list_count.pack(side='left', padx=6)
        self.next_btn = ttk.Button(h, image=self.ic['next'], style='Ico.TButton', command=lambda: self.select(self.doc.ci + 1))
        self.next_btn.pack(side='right')
        self.prev_btn = ttk.Button(h, image=self.ic['prev'], style='Ico.TButton', command=lambda: self.select(self.doc.ci - 1))
        self.prev_btn.pack(side='right', padx=2)
        self.list = ImageList(lf, self, P)
        self.list.grid(row=1, column=0, sticky='nsew')
        self.build_groups(lf)
        # 접기 단추
        self.lst_edge = ttk.Button(body, text='‹', width=1, style='Ico.TButton', command=self.toggle_list)
        self.lst_edge.grid(row=0, column=1, sticky='ns')
        # 가운데: 작업 화면
        self.build_stage(body)
        self.pnl_edge = ttk.Button(body, text='›', width=1, style='Ico.TButton', command=self.toggle_panel)
        self.pnl_edge.grid(row=0, column=3, sticky='ns')
        # 오른쪽: 설정 탭 / 레이아웃
        self.panel = ttk.Frame(body, width=450)
        self.panel.grid(row=0, column=4, sticky='ns')
        self.panel.grid_propagate(False)
        self.panel.rowconfigure(0, weight=1)
        self.panel.columnconfigure(0, weight=1)
        self.build_panel(self.panel)
        self.laypane = ttk.Frame(body, width=560)
        self.laypane.grid_propagate(False)
        self.laypane.rowconfigure(1, weight=1)
        self.laypane.columnconfigure(0, weight=1)
        self.build_laypane(self.laypane)
        if self.lay_on:
            self.panel.grid_remove()
            self.laypane.grid(row=0, column=4, sticky='ns')
        self.bind_keys()
        if DND_OK:
            for w in (self.root, self.cv, self.list.cv):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind('<<Drop>>', self.on_drop)
                except Exception:
                    log_exc('dnd')
        self.set_tab(self.tab, self.sub)
        self.sync()
        self.update()

    def build_stage(self, body):
        P = self.P
        st = ttk.Frame(body, style='Stage.TFrame')
        st.grid(row=0, column=2, sticky='nsew')
        st.rowconfigure(1, weight=1)
        st.columnconfigure(0, weight=1)
        tools = ttk.Frame(st, style='Stage.TFrame', padding=(8, 5))
        tools.grid(row=0, column=0, sticky='ew')
        self.show_seg = Seg(tools, [('edit', '편집 화면', None), ('result', '결과 미리보기', None)], self.set_show,
                            style='Stage.TButton', on_style='StageOn.TButton')
        self.show_seg.pack(side='left')
        self.undo_btn = ttk.Button(tools, image=self.ics['undo'], style='Stage.TButton', command=self.undo)
        self.undo_btn.pack(side='left', padx=(12, 2))
        self.redo_btn = ttk.Button(tools, image=self.ics['redo'], style='Stage.TButton', command=self.redo)
        self.redo_btn.pack(side='left')
        zf = ttk.Frame(tools, style='Stage.TFrame')
        zf.pack(side='right')
        ttk.Button(zf, image=self.ics['fit'], style='Stage.TButton', command=self.fit).pack(side='left', padx=1)
        ttk.Button(zf, text='1:1', style='Stage.TButton', command=self.zoom_one).pack(side='left', padx=1)
        ttk.Button(zf, image=self.ics['minus'], style='Stage.TButton', command=lambda: self.zoom_step(-1)).pack(side='left', padx=1)
        self.zoom_var = tk.DoubleVar(value=500)
        self.zoom_sl = ttk.Scale(zf, from_=0, to=1000, orient='horizontal', length=110, variable=self.zoom_var,
                                 command=self.on_zoom_slider)
        self.zoom_sl.pack(side='left', padx=4)
        ttk.Button(zf, image=self.ics['plus'], style='Stage.TButton', command=lambda: self.zoom_step(1)).pack(side='left', padx=1)
        self.zoom_lb = ttk.Label(zf, text='100%', width=7, style='Stage.TLabel', anchor='e')
        self.zoom_lb.pack(side='left', padx=(4, 0))
        self.cv = tk.Canvas(st, background=P['stage'], highlightthickness=0, bd=0, takefocus=1)
        self.cv.grid(row=1, column=0, sticky='nsew')
        self.cv_img = self.cv.create_image(0, 0, anchor='nw')
        self.cv_txt = self.cv.create_text(0, 0, text='', fill=P['stmute'], font=P['fontl'], justify='center')
        self.toast_lb = tk.Label(st, text='', background='#05272d', foreground='#cfeff4', font=P['fontb'], padx=12, pady=6)
        sb = ttk.Frame(st, style='Stage.TFrame', padding=(8, 3))
        sb.grid(row=2, column=0, sticky='ew')
        self.cur_lb = ttk.Label(sb, text=tr('커서') + ' -', style='Stage.TLabel', width=24)
        self.cur_lb.pack(side='left')
        self.val_lb = ttk.Label(sb, text=tr('값') + ' -', style='Stage.TLabel', width=22)
        self.val_lb.pack(side='left')
        self.prog = ttk.Progressbar(sb, length=160, mode='determinate', maximum=100)
        self.prog_lb = ttk.Label(sb, text='', style='Stage.TLabel')
        self.hint = ttk.Label(sb, text='', style='Stage.TLabel', anchor='w')
        self.hint.pack(side='left', fill='x', expand=True, padx=(10, 0))
        cv = self.cv
        cv.bind('<Configure>', self.on_cv_resize)
        cv.bind('<ButtonPress-1>', self.on_press)
        cv.bind('<B1-Motion>', self.on_motion)
        cv.bind('<ButtonRelease-1>', self.on_release)
        cv.bind('<ButtonPress-2>', self.on_press_mid)
        cv.bind('<B2-Motion>', self.on_motion)
        cv.bind('<ButtonRelease-2>', self.on_release)
        cv.bind('<Motion>', self.on_hover)
        cv.bind('<Leave>', lambda e: (self.cur_lb.configure(text=tr('커서') + ' -'), self.val_lb.configure(text=tr('값') + ' -')))
        cv.bind('<MouseWheel>', self.on_wheel)
        cv.bind('<Button-4>', lambda e: self.zoom_at(1.2, e.x, e.y))
        cv.bind('<Button-5>', lambda e: self.zoom_at(1 / 1.2, e.x, e.y))

    def toggle_list(self):
        if self.lst_frame.winfo_ismapped():
            self.lst_frame.grid_remove()
            self.lst_edge.configure(text='›')
        else:
            self.lst_frame.grid()
            self.lst_edge.configure(text='‹')

    def toggle_panel(self):
        pane = self.laypane if self.lay_on else self.panel
        if pane.winfo_ismapped():
            pane.grid_remove()
            self.pnl_edge.configure(text='‹')
        else:
            pane.grid(row=0, column=4, sticky='ns')
            self.pnl_edge.configure(text='›')

    # ================================================================ 기본 조회
    @property
    def S(self):
        return self.doc.S

    def cur(self):
        return self.doc.cur()

    def G(self, it=None):
        return self.doc.G(it)

    def crop_rect(self, it=None):
        it = it or self.cur()
        return geom.crop_rect(it, self.doc.G(it)) if it else None

    def out_geom(self, it=None, force_w=None):
        it = it or self.cur()
        return geom.out_geom(it, self.doc.G(it), self.S, force_w) if it else None

    def kcur(self):
        o = self.out_geom()
        return geom.kfor(self.S, o['W'], o['H']) if o else 1.0

    def status_of(self, it):
        if not nmpp(it):
            return 'need', '보정 필요'
        if not it.ok:
            return 'need', '값 확인'
        return 'ok', '확인됨'

    def meta_of(self, it):
        q = nmpp(it)
        pre = ('[' + self.doc.grp(it)['name'] + '] ') if len(self.doc.groups) > 1 else ''
        if not q:
            return pre + '스케일 미지정'
        u = {'um': ' µm', 'mm': ' mm'}.get(it.cal['unit'], ' nm')
        d = norm_deg(it.r['deg'])
        return pre + fmt(it.cal['px'], 1) + ' px = ' + fmt(it.cal['nm'], 4) + u + (' · 회전 ' + fmt(d, 1) + '°' if d else '')

    def empty_list_text(self):
        if self.pending_proj:
            need = [x for x in self.pending_proj['items'] if not x.get('done')]
            return '작업 파일을 읽음. 원본 사진 %d장을 찾지 못함: %s' % (len(need), ', '.join(x['name'] for x in need))
        return '“사진 추가”를 누르거나 사진·폴더를 화면에 끌어다 놓으면 추가됨.'

    # ================================================================ 사진 불러오기
    def on_drop(self, e):
        try:
            ps = list(self.root.tk.splitlist(e.data))
        except Exception:
            ps = []
        self.load_files(ps)
        return getattr(e, 'action', None)

    def expand_paths(self, paths):
        out, projs = [], []
        for p in paths:
            if os.path.isdir(p):
                for dp, dn, fn in os.walk(p):
                    dn.sort()
                    for f in sorted(fn):
                        if f.lower().endswith(imgsrc.IMG_EXT):
                            out.append(os.path.join(dp, f))
            elif os.path.isfile(p):
                if p.lower().endswith('.lmeproj'):
                    projs.append(p)
                elif p.lower().endswith(imgsrc.IMG_EXT):
                    out.append(p)
        return out, projs

    def load_files(self, paths):
        files, projs = self.expand_paths(paths)
        for pj in projs[:1]:
            self.proj_open(pj)
            return
        if not files:
            return
        self.ui['lastDir'] = os.path.dirname(files[0])
        self.load_q.extend(files)
        if not self.loading:
            self.loading = True
            self.load_total = len(self.load_q)
            self.load_done = 0
            self.load_first = len(self.doc.items)
            self.load_fail = 0
            threading.Thread(target=self._loader, daemon=True).start()

    def _loader(self):
        while self.load_q:
            p = self.load_q.pop(0)
            self.q.put(('prog', 0, tr('불러오는 중') + ': ' + os.path.basename(p)))
            try:
                src = imgsrc.Source(p, progress=lambda pc: self.q.put(('prog', pc, None)),
                                    status=lambda m: self.q.put(('status', m)))
                det = src.detect_cache
                if det is None:
                    self.q.put(('prog', 0, tr('스케일바 찾는 중') + ': ' + os.path.basename(p)))
                    it_tmp = type('X', (), {})()
                    it_tmp.src = src
                    det = detect.run_detect(it_tmp)
                src.anal = None
                self.q.put(('loaded', p, src, det))
            except Exception as ex:
                log_exc('load ' + p)
                self.q.put(('loadfail', p, str(ex)))
        self.q.put(('loaddone',))

    def on_loaded(self, p, src, det):
        doc = self.doc
        cur = self.cur()
        it = Item(src, doc.G(cur)['id'], doc.lastNm, doc.lastUnit, bd=cur.bd if cur else None)
        if det:
            detect.apply_detect(it, det.get('res'), det.get('s', 1.0))
        detect.apply_meta(it, src.meta)
        r = geom.crop_rect(it, doc.G(it))
        if r and not r['full']:
            top = max(r['h'], math.floor(min(it.M['y1'], it.M['y2'])) - 60) if it.M else it.h
            it.pos['x'] = it.w / 2
            it.pos['y'] = max(0, (top - r['h']) / 2) + r['h'] / 2
            geom.crop_rect(it, doc.G(it))
        self.registry[it.id] = it
        if self.pending_proj:
            P = self.pending_proj
            x = next((x for x in P['items'] if not x.get('done') and
                      os.path.normcase(os.path.basename(x.get('path') or x.get('orig') or x['name'])).lower() == it.orig.lower()), None)
            if x:
                x['done'] = True
                it.orig = it.name
                if apply_proj_item(it, x, doc.groups):
                    it.restored = x['idx']
        doc.items.append(it)
        self.load_done += 1
        if len(doc.items) == self.load_first + 1 and not self.pending_proj:
            self.select(len(doc.items) - 1)
        else:
            self.list.redraw()
            self.update_counts()

    def on_load_done(self):
        self.loading = False
        self.hide_progress()
        if self.load_fail:
            self.toast(tr('%d개 파일을 열지 못함') % self.load_fail)
        if self.pending_proj:
            self.finish_proj()
            return
        n = sum(1 for it in self.doc.items[self.load_first:] if it.meta)
        if n:
            self.toast(tr('메타데이터(배율)를 %d장에서 읽음') % n)
        self.list.redraw()
        self.update()

    def remove_images(self, L):
        if not L:
            return
        doc = self.doc
        i0 = min(doc.items.index(x) for x in L if x in doc.items)
        for x in L:
            if x in doc.items:
                doc.items.remove(x)
            doc.sel.discard(x.id)
            self.proxy_imgs.pop(x.id, None)
        if not doc.items:
            doc.ci = -1
            self.list.redraw()
            self.sync()
            self.update()
        else:
            doc.ci = -1
            self.select(clamp(i0, 0, len(doc.items) - 1))
        self.toast(tr('%d장 삭제함') % len(L))
        self.commit()

    def reorder(self, i, j):
        doc = self.doc
        cur = self.cur()
        it = doc.items.pop(i)
        doc.items.insert(j, it)
        doc.ci = doc.items.index(cur) if cur in doc.items else j
        self.list.redraw()
        self.update()
        self.commit()

    # ================================================================ 선택
    def select(self, i, keep=False):
        doc = self.doc
        if i < 0 or i >= len(doc.items):
            return
        changed = i != doc.ci
        doc.ci = i
        it = doc.items[i]
        if not keep:
            doc.sel = {it.id}
            doc.anchor = it.id
        else:
            doc.sel.add(it.id)
        self.arm_all = 0
        self.shp_sel = -1
        if not it.ok:
            self.set_tab('cal')
        if not nmpp(it):
            self.set_mode('measure')
            self.toast(tr('스케일바를 자동으로 찾지 못함. 스케일 양끝을 드래그해 측정 필요.'))
        elif self.mode == 'measure':
            self.apply_mode('pan')
        if changed or True:
            if self.show == 'result':
                self.fit()
            elif not it.ok and it.M:
                self.zoom_scale()
            elif not nmpp(it):
                self.fit_rect(0, it.h * 0.6, it.w, it.h * 0.4)
            else:
                self.fit()
        self.sync()
        self.update()
        self.list.see(i)

    def pick_sel(self, i, ctrl=False, shift=False, order=None):
        doc = self.doc
        order = order or doc.items
        it = doc.items[i] if 0 <= i < len(doc.items) else None
        if not it:
            return
        if shift:
            a = next((k for k, x in enumerate(order) if x.id == doc.anchor), -1)
            if a < 0:
                a = max(0, order.index(self.cur()) if self.cur() in order else 0)
            b = order.index(it) if it in order else -1
            if b < 0:
                return self.select(i)
            rng = [x.id for x in order[min(a, b):max(a, b) + 1]]
            if not ctrl:
                doc.sel = set()
            doc.sel.update(rng)
            return self.select(i, True)
        if ctrl:
            if it.id in doc.sel and len(doc.sel_list()) > 1:
                doc.sel.discard(it.id)
                doc.anchor = it.id
                if it is self.cur():
                    rest = [x for x in doc.sel_list() if x is not it]
                    doc.sel.discard(it.id)
                    return self.select(doc.items.index(rest[-1]), True)
                self.mark_sel()
                return
            doc.anchor = it.id
            return self.select(i, True)
        self.select(i)

    def clear_sel(self):
        it = self.cur()
        if not it or len(self.doc.sel_list()) < 2:
            return
        self.doc.sel = {it.id}
        self.doc.anchor = it.id
        self.mark_sel()

    def mark_sel(self):
        self.list.redraw()
        self.update_counts()
        self.render_groups()
        if self.lay_on:
            self.schedule_layout(0)

    def update_counts(self):
        n = len(self.doc.sel_list())
        items = self.doc.items
        t = ((tr('%d장') % len(items)) + ((' · ' + tr('%d장 선택') % n) if n > 1 else '')) if items else ''
        self.list_count.configure(text=t)

    # ================================================================ 탭·모드
    def set_tab(self, t, sb=None):
        self.tab = t
        if sb:
            self.sub = sb
        try:
            self.nb.select(self.tab_frames[t])
        except Exception:
            pass
        self.show_sub()
        self.apply_mode('crop' if t == 'crop' else 'bar' if t == 'bar' else 'shp' if t == 'shp'
                        else ('measure' if t == 'cal' and self.mode == 'measure' else 'pan'))

    def on_tab_changed(self, e=None):
        try:
            t = self.nb.index('current')
        except Exception:
            return
        name = ['cal', 'crop', 'adj', 'bar', 'shp', 'exp'][t]
        if name != self.tab:
            self.tab = name
            self.apply_mode('crop' if name == 'crop' else 'bar' if name == 'bar' else 'shp' if name == 'shp' else 'pan')

    def apply_mode(self, m):
        self.mode = m
        if self.show == 'result' and m in ('crop', 'bar', 'measure', 'shp'):
            self.show = 'edit'
            self.fit()
        if m != 'shp':
            self.shp_sel = -1
        tip = TIPS.get(m, '')
        if m not in ('pan', 'bar'):
            tip += ' · Space+드래그 또는 휠 버튼 드래그: 이미지 이동'
        tip += ' · [ ]: 이전/다음 이미지'
        try:
            self.hint.configure(text=tr(tip))
        except Exception:
            pass
        self.sync()
        self.render()

    def set_mode(self, m):
        if m in ('crop', 'bar'):
            return self.set_tab(m)
        if m == 'measure':
            if self.tab != 'cal':
                self.set_tab('cal')
            return self.apply_mode('measure')
        self.apply_mode('pan')

    def set_show(self, v):
        self.show = v
        if v == 'result' and self.mode in ('crop', 'bar', 'measure', 'shp'):
            self.mode = 'pan'
        self.sync()
        self.fit()

    # ================================================================ 화면 확대·이동
    def content_size(self):
        it = self.cur()
        if not it:
            return None
        if self.show == 'result':
            o = self.out_geom(it)
            return o['W'], o['H']
        return it.w, it.h

    def fit_scale(self):
        sz = self.content_size()
        W, H = self.cv_size()
        return min(W / sz[0], H / sz[1]) if sz else 1.0

    def cv_size(self):
        return max(50, self.cv.winfo_width()), max(50, self.cv.winfo_height())

    def zoom_limits(self):
        fs = self.fit_scale()
        return min(fs * 0.5, 0.01), max(40.0, fs * 4)

    def fit(self):
        sz = self.content_size()
        if not sz:
            self.render()
            return
        W, H = self.cv_size()
        s = self.fit_scale()
        self.V.update(s=s, tx=(W - sz[0] * s) / 2, ty=(H - sz[1] * s) / 2)
        self.view_changed()

    def fit_rect(self, x, y, w, h, m=0.95):
        W, H = self.cv_size()
        fs = self.fit_scale()
        s = clamp(min(W / max(1, w), H / max(1, h)) * m, fs * 0.5, max(40.0, fs * 4))
        self.V.update(s=s, tx=W / 2 - (x + w / 2) * s, ty=H / 2 - (y + h / 2) * s)
        self.view_changed()

    def zoom_scale(self):
        it = self.cur()
        M = it.M if it else None
        if not M:
            return self.fit()
        ln = max(20, abs(M['x2'] - M['x1']))
        self.fit_rect(min(M['x1'], M['x2']) - ln * 0.35, M['y1'] - ln * 0.45, ln * 1.7, ln * 0.9)

    def set_zoom(self, s, x=None, y=None):
        lo, hi = self.zoom_limits()
        s = clamp(s, lo, hi)
        W, H = self.cv_size()
        x = W / 2 if x is None else x
        y = H / 2 if y is None else y
        V = self.V
        px, py = (x - V['tx']) / V['s'], (y - V['ty']) / V['s']
        V['s'] = s
        V['tx'], V['ty'] = x - px * s, y - py * s
        self.clamp_pan()
        self.view_changed()

    def zoom_at(self, f, x, y):
        self.set_zoom(self.V['s'] * f, x, y)

    def zoom_step(self, d):
        self.set_zoom(self.V['s'] * (1.25 if d > 0 else 0.8))

    def zoom_one(self):
        self.set_zoom(1.0)

    def on_wheel(self, e):
        self.zoom_at(1.2 if e.delta > 0 else 1 / 1.2, e.x, e.y)

    def on_zoom_slider(self, v):
        if getattr(self, '_zsync', False):
            return
        lo, hi = self.zoom_limits()
        s = lo * (hi / lo) ** (float(v) / 1000.0)
        self.set_zoom(s)

    def clamp_pan(self):
        sz = self.content_size()
        if not sz:
            return
        W, H = self.cv_size()
        V = self.V
        cw, ch = sz[0] * V['s'], sz[1] * V['s']
        m = 60
        V['tx'] = clamp(V['tx'], min(m - cw, (W - cw) / 2), max(W - m, (W - cw) / 2))
        V['ty'] = clamp(V['ty'], min(m - ch, (H - ch) / 2), max(H - m, (H - ch) / 2))

    def view_changed(self):
        lo, hi = self.zoom_limits()
        self._zsync = True
        try:
            self.zoom_var.set(1000 * math.log(max(self.V['s'], lo) / lo) / math.log(hi / lo))
        except Exception:
            pass
        self._zsync = False
        self.zoom_lb.configure(text=fmt(self.V['s'] * 100, 1 if self.V['s'] < 0.1 else 0) + '%')
        self.render()

    def on_cv_resize(self, e):
        if not getattr(self, '_fitted', False) and self.cur():
            self._fitted = True
            self.fit()
        else:
            self.clamp_pan()
            self.render()

    def to_img(self, x, y):
        V = self.V
        return (x - V['tx']) / V['s'], (y - V['ty']) / V['s']

    # ================================================================ 그리기
    def render(self):
        if not self._render_pending:
            self._render_pending = True
            self.root.after_idle(self.draw)

    def proxy_image(self, it):
        im = self.proxy_imgs.get(it.id)
        if im is None:
            im = draw.image_from_rgba(pixels.rgba_np(it.src.proxy))
            self.proxy_imgs[it.id] = im
        return im

    def draw(self):
        self._render_pending = False
        try:
            self._draw()
        except Exception:
            log_exc('draw')

    def _draw(self):
        W, H = self.cv_size()
        it = self.cur()
        cv = self.cv
        if not it:
            cv.itemconfigure(self.cv_img, image='')
            cv.coords(self.cv_txt, W / 2, H / 2)
            cv.itemconfigure(self.cv_txt, text=tr('사진 파일이나 폴더를 여기로 끌어다 놓거나\n[사진 추가] 버튼으로 불러오세요\n(TIFF 2GB 이상도 가능)'))
            return
        cv.itemconfigure(self.cv_txt, text='')
        surf = draw.surface(W, H)
        c = surf.getCanvas()
        c.clear(draw.color(self.P['stage']))
        if self.show == 'result':
            self.paint_result(c, it, W, H)
        else:
            self.paint_edit(c, it, W, H)
            self.paint_minimap(c, it, W, H)
        a = draw.snapshot_rgba(surf, unpremul=False)
        rgb = np.ascontiguousarray(a[:, :, :3])
        self.photo = tk.PhotoImage(data=b'P6\n%d %d\n255\n' % (W, H) + rgb.tobytes(), format='ppm')
        cv.itemconfigure(self.cv_img, image=self.photo)
        self.schedule_hq()

    def lut_paint(self, it):
        p = skia.Paint(AntiAlias=True)
        cf = pixels.lut_filter(it.adj)
        if cf:
            p.setColorFilter(cf)
        return p

    def paint_edit(self, c, it, W, H):
        V = self.V
        s = V['s']
        g = self.G(it)
        S = self.S
        paint = self.lut_paint(it)
        k = it.src.proxy_k
        c.save()
        c.translate(V['tx'], V['ty'])
        c.scale(s, s)
        c.save()
        c.clipRect(skia.Rect.MakeWH(it.w, it.h))
        c.save()
        c.scale(1 / k, 1 / k)
        z = s / k
        samp = skia.SamplingOptions() if z >= 3 else (skia.SamplingOptions(skia.FilterMode.kLinear) if z >= 1 else
                                                     skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear))
        c.drawImage(self.proxy_image(it), 0, 0, samp, paint)
        c.restore()
        hq = self.hq.get('edit')
        if hq and hq['id'] == it.id:
            x, y, w, h = hq['rect']
            c.drawImageRect(hq['img'], skia.Rect.MakeXYWH(x, y, w, h), skia.SamplingOptions(skia.FilterMode.kLinear), paint)
        c.restore()
        if it.shapes:
            draw.draw_shapes(c, it.shapes, self.shp_unit(it))
        r = self.crop_rect(it)
        acc = draw.color(ACC)
        if not r['full']:
            P = geom.corners(r)
            path = skia.Path()
            path.addRect(skia.Rect.MakeWH(it.w, it.h))
            path.moveTo(*P[0])
            for q in P[1:]:
                path.lineTo(*q)
            path.close()
            path.setFillType(skia.PathFillType.kEvenOdd)
            c.drawPath(path, skia.Paint(AntiAlias=True, Color=skia.Color4f(0, 0, 0, 0.55).toColor()))
            pl = skia.Path()
            pl.moveTo(*P[0])
            for q in P[1:]:
                pl.lineTo(*q)
            pl.close()
            c.drawPath(pl, skia.Paint(AntiAlias=True, Color=acc, Style=skia.Paint.kStroke_Style, StrokeWidth=1.5 / s,
                                      PathEffect=skia.DashPathEffect.Make([6 / s, 4 / s], 0)))
        c.save()
        c.translate(r['cx'], r['cy'])
        c.rotate(r['deg'])
        c.translate(-r['w'] / 2, -r['h'] / 2)
        o = self.out_geom(it)
        c.save()
        c.scale(1 / o['fx'], 1 / o['fy'])
        kk = geom.kfor(S, o['W'], o['H'])
        if not r['full'] or it.bd.get('on'):
            draw.draw_border(c, o['W'], o['H'], it.bd, kk)
        gb = geom.layout_bar(o['W'], o['H'], o['q'], g, S)
        if gb:
            draw.draw_bar(c, gb, g['bar'], g['label'], g['bg'], kk)
            if self.mode == 'bar':
                c.drawRect(skia.Rect.MakeXYWH(gb['gx'] - 0.5, gb['gy'] - 0.5, gb['gw'] + 1, gb['gh'] + 1),
                           skia.Paint(AntiAlias=True, Color=draw.color('#ffd84a'), Style=skia.Paint.kStroke_Style,
                                      StrokeWidth=o['fx'] / s))
        c.restore()
        if not r['full'] and self.mode == 'crop':
            hy = -28 / s
            c.drawLine(r['w'] / 2, 0, r['w'] / 2, hy, skia.Paint(AntiAlias=True, Color=acc, StrokeWidth=1.5 / s))
            c.drawCircle(r['w'] / 2, hy, 7 / s, skia.Paint(AntiAlias=True, Color=acc))
        if not r['full'] and self.mode in ('crop', 'pan'):
            hs = 9 / s
            for u, v in ((0, 0), (0.5, 0), (1, 0), (1, 0.5), (1, 1), (0.5, 1), (0, 1), (0, 0.5)):
                rr = skia.Rect.MakeXYWH(u * r['w'] - hs / 2, v * r['h'] - hs / 2, hs, hs)
                c.drawRect(rr, skia.Paint(Color=skia.ColorWHITE))
                c.drawRect(rr, skia.Paint(AntiAlias=True, Color=draw.color('#0b6f7e'), Style=skia.Paint.kStroke_Style,
                                          StrokeWidth=1.5 / s))
        c.restore()
        if self.mode == 'shp' and 0 <= self.shp_sel < len(it.shapes):
            draw.draw_shape_sel(c, it.shapes[self.shp_sel], s)
        M = it.M
        if M:
            c.drawLine(M['x1'], M['y1'], M['x2'], M['y2'], skia.Paint(AntiAlias=True, Color=acc, StrokeWidth=2 / s))
            tk_ = 10 / s
            for x, y in ((M['x1'], M['y1']), (M['x2'], M['y2'])):
                c.drawLine(x, y - tk_, x, y + tk_, skia.Paint(AntiAlias=True, Color=acc, StrokeWidth=1.5 / s))
        c.restore()
        # 화면 좌표 글씨
        if not r['full'] and (self.mode == 'crop' or (self.drag and self.drag.get('t') == 'resize')):
            P = geom.corners(r)
            q = nmpp(it)
            u = self.S['opt']['unit']
            tx = min(p[0] for p in P) * s + V['tx']
            ty = min(p[1] for p in P) * s + V['ty'] - 10
            t = '%s × %s %s (%d × %d px)' % (fmt(nm_to(r['w'] * q, u), 2), fmt(nm_to(r['h'] * q, u), 2),
                                            UNIT_LABEL[u], r['w'], r['h'])
            self.screen_label(c, t, tx, max(20, ty), W, align='left')
        if M:
            sx = (M['x1'] + M['x2']) / 2 * s + V['tx']
            sy = min(M['y1'], M['y2']) * s + V['ty'] - 18
            self.screen_label(c, fmt(math.hypot(M['x2'] - M['x1'], M['y2'] - M['y1']), 2) + ' px', sx, sy, W, align='center')

    def screen_label(self, c, t, x, y, W, align='left'):
        fam = self.P['family']
        tl, tw, ta, td, adv = draw.measure(t, fam, 13, True)
        bw = tw + 12
        x0 = clamp(x - (bw / 2 if align == 'center' else 0), 4, W - bw - 4)
        c.drawRect(skia.Rect.MakeXYWH(x0, y - 15, bw, 21), skia.Paint(Color=draw.color('#05272d')))
        draw.draw_text(c, t, x0 + 6 + tl, y, fam, 13, True, False, draw.color('#cfeff4'))

    def paint_result(self, c, it, W, H):
        V = self.V
        s = V['s']
        S = self.S
        g = self.G(it)
        o = self.out_geom(it)
        paint = self.lut_paint(it)
        c.save()
        c.translate(V['tx'], V['ty'])
        c.scale(s, s)
        c.save()
        c.clipRect(skia.Rect.MakeWH(o['W'], o['H']))
        c.drawRect(skia.Rect.MakeWH(o['W'], o['H']),
                   skia.Paint(Color=skia.ColorWHITE if S['opt']['fill'] == 'white' else skia.ColorBLACK))
        c.save()
        c.concat(pixels.out_from_img(o))
        k = it.src.proxy_k
        c.scale(1 / k, 1 / k)
        c.drawImage(self.proxy_image(it), 0, 0, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear), paint)
        c.restore()
        hq = self.hq.get('result')
        if hq and hq['id'] == it.id and hq.get('sig') == self.result_sig(it, o):
            x, y, w, h = hq['rect']
            c.drawImageRect(hq['img'], skia.Rect.MakeXYWH(x, y, w, h),
                            skia.SamplingOptions() if s >= 1 else skia.SamplingOptions(skia.FilterMode.kLinear), paint)
        c.restore()
        pixels.paint_overlays(c, it, o, g, S)
        c.restore()

    def paint_minimap(self, c, it, W, H):
        self.mm_rect = None
        fs = self.fit_scale()
        if self.V['s'] < fs * 1.5:
            return
        p = it.src.proxy
        k = min(170 / p.width, 130 / p.height)
        mw, mh = p.width * k, p.height * k
        x0, y0 = 10, H - mh - 10
        c.drawRect(skia.Rect.MakeXYWH(x0 - 2, y0 - 2, mw + 4, mh + 4), skia.Paint(Color=skia.Color4f(0, 0, 0, 0.6).toColor()))
        c.save()
        c.translate(x0, y0)
        c.scale(k, k)
        c.drawImage(self.proxy_image(it), 0, 0, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear),
                    self.lut_paint(it))
        c.restore()
        V = self.V
        s = V['s']
        f = k * p.width / it.w
        rx, ry = (-V['tx'] / s) * f, (-V['ty'] / s) * f
        rw, rh = W / s * f, H / s * f
        c.save()
        c.clipRect(skia.Rect.MakeXYWH(x0, y0, mw, mh))
        c.drawRect(skia.Rect.MakeXYWH(x0 + rx, y0 + ry, rw, rh),
                   skia.Paint(AntiAlias=True, Color=draw.color('#ffd84a'), Style=skia.Paint.kStroke_Style, StrokeWidth=1.5))
        c.restore()
        self.mm_rect = (x0, y0, mw, mh, f)

    # ---------- 고화질 영역 (백그라운드)
    def result_sig(self, it, o):
        r = o['r']
        return (round(r['cx'], 2), round(r['cy'], 2), r['w'], r['h'], round(r['deg'], 3), o['W'], o['H'],
                self.S['opt']['fill'])

    def schedule_hq(self):
        if self._hq_job:
            self.root.after_cancel(self._hq_job)
        self._hq_job = self.root.after(140, self.request_hq)

    def request_hq(self):
        self._hq_job = None
        it = self.cur()
        if not it:
            return
        W, H = self.cv_size()
        V = self.V
        s = V['s']
        k = it.src.proxy_k
        if self.show == 'edit':
            if s <= k * 1.02:
                return
            ix0, iy0 = max(0.0, -V['tx'] / s), max(0.0, -V['ty'] / s)
            ix1, iy1 = min(float(it.w), (W - V['tx']) / s), min(float(it.h), (H - V['ty']) / s)
            if ix1 <= ix0 or iy1 <= iy0:
                return
            ow, oh = max(1, int(round((ix1 - ix0) * s))), max(1, int(round((iy1 - iy0) * s)))
            key = (it.id, int(ix0), int(iy0), int(ix1), int(iy1), ow, oh)
            hq = self.hq.get('edit')
            if hq and hq['key'] == key:
                return
            src = it.src
            self.worker.submit('edit', key, lambda: (it.id, pixels.view_region(src, ix0, iy0, ix1 - ix0, iy1 - iy0, ow, oh)))
        else:
            o = self.out_geom(it)
            if s * o['fx'] <= k * 1.02 and s < 1:
                return
            wx0, wy0 = max(0.0, -V['tx'] / s), max(0.0, -V['ty'] / s)
            wx1, wy1 = min(float(o['W']), (W - V['tx']) / s), min(float(o['H']), (H - V['ty']) / s)
            if wx1 <= wx0 or wy1 <= wy0:
                return
            sig = self.result_sig(it, o)
            key = (it.id, int(wx0), int(wy0), int(wx1), int(wy1), round(s, 5), sig)
            hq = self.hq.get('result')
            if hq and hq['key'] == key:
                return
            doc2, it2 = self.snapshot_for([it])
            itc = it2[0]
            o2 = geom.out_geom(itc, doc2.G(itc), doc2.S)
            self.worker.submit('result', key, lambda: (it.id, pixels.result_region(itc, doc2, o2, wx0, wy0, wx1 - wx0, wy1 - wy0, s), sig))

    def on_hq(self, kind, key, res):
        it = self.cur()
        if not it or res[0] != it.id:
            return
        a, rect = res[1]
        self.hq[kind] = {'id': it.id, 'key': key, 'img': draw.image_from_rgba(a), 'rect': rect,
                         'sig': res[2] if len(res) > 2 else None}
        self.render()

    # ================================================================ 마우스
    def shp_unit(self, it):
        o = self.out_geom(it)
        return 1 / o['fx'] if o else 1.0

    def hit_crop(self, px, py, r):
        lx, ly = geom.to_local(px, py, r)
        s = self.V['s']
        tol = 9 / s
        if self.mode == 'crop' and math.hypot(lx - r['w'] / 2, ly + 28 / s) <= 14 / s:
            return {'t': 'rot'}
        if lx < -tol or ly < -tol or lx > r['w'] + tol or ly > r['h'] + tol:
            return None
        sx = -1 if abs(lx) <= tol else (1 if abs(lx - r['w']) <= tol else 0)
        sy = -1 if abs(ly) <= tol else (1 if abs(ly - r['h']) <= tol else 0)
        if sx or sy:
            return {'t': 'resize', 'sx': sx, 'sy': sy}
        return {'t': 'inside'}

    def cursor_for(self, h, r):
        if not h:
            return 'crosshair' if self.mode in ('crop', 'measure') else 'fleur'
        if h['t'] == 'rot':
            return 'exchange'
        if h['t'] == 'inside':
            return 'fleur'
        d = (math.degrees(math.atan2(h['sy'], h['sx']) + r['a']) % 180 + 180) % 180
        if d < 22.5 or d >= 157.5:
            return 'sb_h_double_arrow'
        if d < 67.5:
            return 'size_nw_se'
        if d < 112.5:
            return 'sb_v_double_arrow'
        return 'size_ne_sw'

    def set_cursor(self, cur):
        try:
            self.cv.configure(cursor=cur)
        except tk.TclError:
            self.cv.configure(cursor={'size_nw_se': 'sizing', 'size_ne_sw': 'sizing'}.get(cur, 'fleur'))

    def bar_hit(self, px, py):
        it = self.cur()
        o = self.out_geom()
        if not o:
            return None
        gb = geom.layout_bar(o['W'], o['H'], o['q'], self.G(), self.S)
        if not gb:
            return None
        lx, ly = geom.to_local(px, py, o['r'])
        lx, ly = lx * o['fx'], ly * o['fy']
        t = 4 / (self.V['s'] / o['fx'])
        if gb['gx'] - t <= lx <= gb['gx'] + gb['gw'] + t and gb['gy'] - t <= ly <= gb['gy'] + gb['gh'] + t:
            return o, gb, lx, ly
        return None

    def start_pan(self, e):
        self.drag = {'t': 'pan', 'x': e.x, 'y': e.y, 'tx': self.V['tx'], 'ty': self.V['ty']}
        self.set_cursor('fleur')

    def mm_hit(self, x, y):
        m = self.mm_rect
        if not m:
            return None
        x0, y0, mw, mh, f = m
        if x0 <= x <= x0 + mw and y0 <= y <= y0 + mh:
            return (x - x0) / f, (y - y0) / f
        return None

    def mm_go(self, ix, iy):
        W, H = self.cv_size()
        s = self.V['s']
        self.V['tx'], self.V['ty'] = W / 2 - ix * s, H / 2 - iy * s
        self.clamp_pan()
        self.view_changed()

    def on_press_mid(self, e):
        if self.cur():
            self.start_pan(e)

    def on_press(self, e):
        self.cv.focus_set()
        self.del_ctx = 'view'
        it = self.cur()
        if not it:
            return
        if self.show == 'edit':
            mm = self.mm_hit(e.x, e.y)
            if mm:
                self.drag = {'t': 'mm'}
                self.mm_go(*mm)
                return
        if self.space:
            return self.start_pan(e)
        px, py = self.to_img(e.x, e.y)
        if self.show == 'result':
            return self.start_pan(e)
        if self.mode == 'measure':
            x, y = js_round(px), math.floor(py) + 0.5
            it.M = {'x1': x, 'y1': y, 'x2': x, 'y2': y}
            self.drag = {'t': 'measure'}
            self.sync()
            self.update()
            return
        if self.mode == 'shp' and (self.shp_tool != 'select' or self.shp_hit(px, py)['i'] >= 0):
            self.shp_down(px, py, e)
            return
        if self.mode == 'shp':
            self.shp_sel = -1
            self.shp_ui()
        if self.mode == 'bar':
            B = self.bar_hit(px, py)
            if B:
                o, gb, lx, ly = B
                self.G()['bar']['anchor'] = 'custom'
                self.drag = {'t': 'bar', 'dx': lx - gb['gx'], 'dy': ly - gb['gy'], 'fx': gb['fx'], 'fy': gb['fy']}
                self.sync()
                self.update()
                return
        r = self.crop_rect()
        if not r['full']:
            h = self.hit_crop(px, py, r)
            if h and h['t'] == 'rot':
                self.drag = {'t': 'rot'}
                return
            if h and h['t'] == 'resize':
                self.drag = {'t': 'resize', 'sx': h['sx'], 'sy': h['sy'], 'w0': r['w'], 'h0': r['h'],
                             'c0': (r['cx'], r['cy']), 'a': r['a'], 'q': nmpp(it)}
                self.render()
                return
            if h and h['t'] == 'inside':
                self.drag = {'t': 'crop', 'dx': px - r['cx'], 'dy': py - r['cy']}
                return
            if self.mode == 'crop':
                it.pos['x'], it.pos['y'] = px, py
                r = self.crop_rect()
                self.drag = {'t': 'crop', 'dx': px - r['cx'], 'dy': py - r['cy']}
                self.sync()
                self.update()
                return
        elif self.mode == 'crop':
            self.toast(tr('자르기 사용을 켜야 함') if nmpp(it) else tr('먼저 보정 필요'))
            return
        self.start_pan(e)

    def on_motion(self, e):
        d = self.drag
        if not d:
            return
        it = self.cur()
        if d['t'] == 'pan':
            self.V['tx'] = d['tx'] + e.x - d['x']
            self.V['ty'] = d['ty'] + e.y - d['y']
            self.clamp_pan()
            self.render()
            return
        if d['t'] == 'mm':
            mm = self.mm_hit(e.x, e.y)
            if mm:
                self.mm_go(*mm)
            return
        if not it:
            return
        px, py = self.to_img(e.x, e.y)
        shift = bool(e.state & 0x1)
        if d['t'].startswith('shp'):
            self.shp_move(px, py, shift)
            self.render()
            return
        if d['t'] == 'measure':
            M = it.M
            M['x2'] = js_round(px)
            M['y2'] = M['y1'] if self.S['opt']['hlock'] else math.floor(py) + 0.5
            it.cal['px'] = math.hypot(M['x2'] - M['x1'], M['y2'] - M['y1'])
        elif d['t'] == 'crop':
            it.pos['x'], it.pos['y'] = px - d['dx'], py - d['dy']
        elif d['t'] == 'resize':
            sx, sy, w0, h0, (cx0, cy0), a, q = d['sx'], d['sy'], d['w0'], d['h0'], d['c0'], d['a'], d['q']
            co, sn = math.cos(a), math.sin(a)
            dx, dy = px - cx0, py - cy0
            Px, Py = dx * co + dy * sn, -dx * sn + dy * co
            ax, ay = -sx * w0 / 2, -sy * h0 / 2
            w = max(8, sx * (Px - ax)) if sx else w0
            h = max(8, sy * (Py - ay)) if sy else h0
            C = self.G()['crop']
            if C['square']:
                w = h = max(w, h) if sx and sy else (w if sx else h)
            w, h = min(w, it.w), min(h, it.h)
            ncx = ax + sx * w / 2 if sx else 0
            ncy = ay + sy * h / 2 if sy else 0
            it.pos['x'] = cx0 + ncx * co - ncy * sn
            it.pos['y'] = cy0 + ncx * sn + ncy * co
            C['wNm'] = max(1e-9, w * q)
            C['hNm'] = C['wNm'] if C['square'] else max(1e-9, h * q)
        elif d['t'] == 'rot':
            r = self.crop_rect()
            dg = math.degrees(math.atan2(py - r['cy'], px - r['cx'])) + 90
            dg = round(dg / 15) * 15 if shift else round(dg * 10) / 10
            it.r['deg'] = norm_deg(dg)
        elif d['t'] == 'bar':
            o = self.out_geom()
            lx, ly = geom.to_local(px, py, o['r'])
            B = self.G()['bar']
            B['cx'] = clamp((lx * o['fx'] - d['dx']) / d['fx'], 0, 1) if d['fx'] else 0
            B['cy'] = clamp((ly * o['fy'] - d['dy']) / d['fy'], 0, 1) if d['fy'] else 0
        self.sync()
        self.update()

    def on_release(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        if d['t'] == 'shpNew':
            self.shp_end()
        if d['t'] in ('pan', 'mm'):
            self.on_hover(e)
            return
        it = self.cur()
        if d['t'] == 'measure' and it and it.cal['px'] < 2:
            it.M = None
            it.cal['px'] = 0.0
        self.sync()
        self.update()
        self.commit()

    def on_hover(self, e):
        it = self.cur()
        if not it:
            return
        px, py = self.to_img(e.x, e.y)
        if self.show == 'edit' and 0 <= px < it.w and 0 <= py < it.h:
            x, y = int(px), int(py)
            self.cur_lb.configure(text='%s %d, %d px' % (tr('커서'), x, y))
            now = time.time()
            if now - self._last_pt > 0.06:
                self._last_pt = now
                v = it.src.getpoint(x, y)
                if v is not None:
                    self.val_lb.configure(text='%s %s' % (tr('값'), ', '.join(fmt(t, 0) for t in v[:4])))
        else:
            self.cur_lb.configure(text=tr('커서') + ' -')
            self.val_lb.configure(text=tr('값') + ' -')
        if self.drag:
            return
        if self.space or self.show == 'result':
            self.set_cursor('fleur')
            return
        if self.show == 'edit' and self.mm_hit(e.x, e.y):
            self.set_cursor('hand2')
            return
        if self.mode == 'shp' and (self.shp_tool != 'select' or self.shp_hit(px, py)['i'] >= 0):
            self.set_cursor('crosshair' if self.shp_tool != 'select' else ('hand2' if self.shp_hit(px, py).get('h') else 'fleur'))
            return
        if self.mode == 'bar' and self.bar_hit(px, py):
            self.set_cursor('fleur')
            return
        if self.mode != 'measure':
            r = self.crop_rect()
            self.set_cursor(self.cursor_for(None if r['full'] else self.hit_crop(px, py, r), r))
        else:
            self.set_cursor('crosshair')

    # ---------- 도형
    def shp_hit(self, px, py):
        it = self.cur()
        s = self.V['s']
        t = 8 / s
        if not it:
            return {'i': -1}
        sh0 = it.shapes[self.shp_sel] if 0 <= self.shp_sel < len(it.shapes) else None
        if sh0:
            for h, x, y in draw.shape_handles(sh0):
                if abs(px - x) <= t and abs(py - y) <= t:
                    return {'i': self.shp_sel, 'h': h}
        u = self.shp_unit(it)
        for i in range(len(it.shapes) - 1, -1, -1):
            sh = it.shapes[i]
            tol = t + sh['w'] * u / 2
            if sh['t'] == 'arrow':
                dx, dy = sh['x2'] - sh['x1'], sh['y2'] - sh['y1']
                l2 = dx * dx + dy * dy or 1
                kk = clamp(((px - sh['x1']) * dx + (py - sh['y1']) * dy) / l2, 0, 1)
                if math.hypot(px - sh['x1'] - kk * dx, py - sh['y1'] - kk * dy) <= tol:
                    return {'i': i}
            else:
                x, y = min(sh['x1'], sh['x2']), min(sh['y1'], sh['y2'])
                w, h = abs(sh['x2'] - sh['x1']), abs(sh['y2'] - sh['y1'])
                if sh['t'] == 'rect':
                    if x - tol <= px <= x + w + tol and y - tol <= py <= y + h + tol:
                        return {'i': i}
                elif ((px - x - w / 2) / (w / 2 + tol)) ** 2 + ((py - y - h / 2) / (h / 2 + tol)) ** 2 <= 1:
                    return {'i': i}
        return {'i': -1}

    def shp_down(self, px, py, e):
        it = self.cur()
        if self.shp_tool == 'select':
            H = self.shp_hit(px, py)
            self.shp_sel = H['i']
            if H['i'] >= 0:
                sh = it.shapes[H['i']]
                self.drag = {'t': 'shpH', 'h': H['h']} if H.get('h') else {'t': 'shpMove', 'x0': px, 'y0': py, 'o': dict(sh)}
            self.shp_ui()
            self.render()
            return
        dd = self.S['shp']
        sh = {'t': self.shp_tool, 'x1': px, 'y1': py, 'x2': px, 'y2': py, 'color': dd['color'], 'w': dd['w'],
              'ds': dd.get('ds') or 'solid'}
        if self.shp_tool == 'arrow':
            sh.update(hs=dd['hs'], he=dd['he'], hz=dd['hz'])
        it.shapes.append(sh)
        self.shp_sel = len(it.shapes) - 1
        self.drag = {'t': 'shpNew'}
        self.shp_ui()
        self.render()

    @staticmethod
    def shp_constrain(sh, shift, ex, ey, ax, ay):
        if not shift:
            return ex, ey
        dx, dy = ex - ax, ey - ay
        if sh['t'] == 'arrow':
            a = round(math.atan2(dy, dx) / (math.pi / 4)) * math.pi / 4
            ln = math.hypot(dx, dy)
            return ax + ln * math.cos(a), ay + ln * math.sin(a)
        m = max(abs(dx), abs(dy))
        return ax + math.copysign(m, dx or 1), ay + math.copysign(m, dy or 1)

    def shp_move(self, px, py, shift):
        it = self.cur()
        sh = it.shapes[self.shp_sel] if it and 0 <= self.shp_sel < len(it.shapes) else None
        if not sh:
            return
        d = self.drag
        if d['t'] == 'shpNew':
            sh['x2'], sh['y2'] = self.shp_constrain(sh, shift, px, py, sh['x1'], sh['y1'])
        elif d['t'] == 'shpMove':
            dx, dy = px - d['x0'], py - d['y0']
            o = d['o']
            sh['x1'], sh['y1'], sh['x2'], sh['y2'] = o['x1'] + dx, o['y1'] + dy, o['x2'] + dx, o['y2'] + dy
        elif d['t'] == 'shpH':
            h = d['h']
            if h == 'p1':
                sh['x1'], sh['y1'] = self.shp_constrain(sh, shift, px, py, sh['x2'], sh['y2'])
            elif h == 'p2':
                sh['x2'], sh['y2'] = self.shp_constrain(sh, shift, px, py, sh['x1'], sh['y1'])
            else:
                L, R = min(sh['x1'], sh['x2']), max(sh['x1'], sh['x2'])
                T, B = min(sh['y1'], sh['y2']), max(sh['y1'], sh['y2'])
                ax = R if h[1] == 'l' else L
                ay = B if h[0] == 't' else T
                nx, ny = self.shp_constrain(sh, shift, px, py, ax, ay)
                sh['x1'], sh['y1'], sh['x2'], sh['y2'] = ax, ay, nx, ny
                d['h'] = ('t' if ny < ay else 'b') + ('l' if nx < ax else 'r')

    def shp_end(self):
        it = self.cur()
        sh = it.shapes[self.shp_sel] if it and 0 <= self.shp_sel < len(it.shapes) else None
        if not sh:
            return
        if math.hypot(sh['x2'] - sh['x1'], sh['y2'] - sh['y1']) * self.V['s'] < 4:
            it.shapes.pop(self.shp_sel)
            self.shp_sel = -1
        self.shp_ui()

    def shp_delete(self):
        it = self.cur()
        if not it or self.shp_sel < 0:
            return
        it.shapes.pop(self.shp_sel)
        self.shp_sel = -1
        self.shp_ui()
        self.update()
        self.commit()

    # ================================================================ 키보드
    def bind_keys(self):
        r = self.root
        r.bind('<KeyPress-space>', self.on_space_down)
        r.bind('<KeyRelease-space>', self.on_space_up)
        r.bind('<Control-z>', lambda e: self.key_undo(e, False))
        r.bind('<Control-Z>', lambda e: self.key_undo(e, True))
        r.bind('<Control-y>', lambda e: self.key_undo(e, True))
        r.bind('<Key>', self.on_key)
        r.bind('<F5>', lambda e: self.open_present())

    def typing(self):
        w = self.root.focus_get()
        return isinstance(w, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, tk.Spinbox, ttk.Spinbox))

    def on_space_down(self, e):
        if self.typing():
            return
        self.space = True
        if not self.drag:
            self.set_cursor('fleur')
        return 'break'

    def on_space_up(self, e):
        self.space = False

    def key_undo(self, e, redo):
        w = self.root.focus_get()
        if isinstance(w, (tk.Entry, ttk.Entry, tk.Text)):
            return
        self.root.focus_set()
        self.redo() if redo else self.undo()
        return 'break'

    def on_key(self, e):
        if self.typing():
            if e.keysym == 'Return' and getattr(e.widget, '_confirm', False):
                self.confirm_cur(True)
            return
        k = e.keysym
        it = self.cur()
        if k in ('Delete', 'BackSpace'):
            if self.del_ctx == 'lay' and self.lay_on:
                L = [x for x in self.doc.sel_list() if nmpp(x) and x.lay]
                if L:
                    for x in L:
                        x.lay = False
                    self.update()
                    self.toast(tr('%d장을 레이아웃에서 뺌') % len(L))
                    return 'break'
            if self.del_ctx == 'list' and self.doc.items:
                self.remove_images(self.doc.sel_list())
                return 'break'
            if self.mode == 'shp' and self.shp_sel >= 0:
                self.shp_delete()
                return 'break'
            return
        if k == 'Escape':
            if self.mode == 'shp' and self.shp_sel >= 0:
                self.shp_sel = -1
                self.shp_ui()
                self.render()
                return
            if self.mode == 'measure':
                return self.apply_mode('pan')
            if len(self.doc.sel_list()) > 1:
                self.select(self.doc.ci)
                self.toast(tr('여러 장 선택 해제'))
            return
        if k == 'Return' and it and not it.ok and nmpp(it):
            self.confirm_cur(True)
            return
        if k == 'bracketleft':
            return self.select(self.doc.ci - 1)
        if k == 'bracketright':
            return self.select(self.doc.ci + 1)
        if self.mode == 'crop' and it and k.lower() in ('q', 'e'):
            step = 1 if e.state & 0x1 else 0.1
            it.r['deg'] = norm_deg(round((it.r['deg'] + (1 if k.lower() == 'e' else -1) * step) * 10) / 10)
            self.sync()
            self.update()
            self.schedule_commit()
            return
        dd = {'Left': (-1, 0), 'Right': (1, 0), 'Up': (0, -1), 'Down': (0, 1)}.get(k)
        if not dd or not it:
            return
        kk = 10 if e.state & 0x1 else 1
        if self.mode == 'measure' and it.M:
            it.M['x2'] += dd[0] * kk
            if not self.S['opt']['hlock']:
                it.M['y2'] += dd[1] * kk
            it.cal['px'] = math.hypot(it.M['x2'] - it.M['x1'], it.M['y2'] - it.M['y1'])
        elif self.mode == 'crop':
            it.pos['x'] += dd[0] * kk
            it.pos['y'] += dd[1] * kk
        elif self.mode == 'bar':
            o = self.out_geom()
            gb = geom.layout_bar(o['W'], o['H'], o['q'], self.G(), self.S)
            if not gb:
                return
            B = self.G()['bar']
            B['anchor'] = 'custom'
            B['cx'] = clamp((gb['gx'] + dd[0] * kk) / gb['fx'], 0, 1) if gb['fx'] else 0
            B['cy'] = clamp((gb['gy'] + dd[1] * kk) / gb['fy'], 0, 1) if gb['fy'] else 0
        else:
            return
        self.sync()
        self.update()
        self.schedule_commit()
        return 'break'

    # ================================================================ 되돌리기
    def schedule_commit(self):
        if self._commit_job:
            self.root.after_cancel(self._commit_job)
        self._commit_job = self.root.after(450, self.commit)

    def commit(self):
        if self._commit_job:
            self.root.after_cancel(self._commit_job)
            self._commit_job = None
        self.doc.commit()
        self.hist_ui()

    def hist_ui(self):
        try:
            self.undo_btn.state(['!disabled'] if self.doc.hist_u else ['disabled'])
            self.redo_btn.state(['!disabled'] if self.doc.hist_r else ['disabled'])
        except Exception:
            pass

    def undo(self):
        self.commit()
        doc = self.doc
        if not doc.hist_u:
            return self.toast(tr('되돌릴 작업 없음'))
        st, idx = doc.hist_u.pop()
        doc.hist_r.append((doc.hist_last, idx))
        self._restore(st, idx)
        self.toast(tr('뒤로 (남은 단계 %d)') % len(doc.hist_u))

    def redo(self):
        self.commit()
        doc = self.doc
        if not doc.hist_r:
            return self.toast(tr('다시 실행할 작업 없음'))
        st, idx = doc.hist_r.pop()
        doc.hist_u.append((doc.hist_last, idx))
        self._restore(st, idx)
        self.toast(tr('앞으로'))

    def _restore(self, st, idx):
        prev = self.cur()
        self.doc.restore(st, idx, self.registry)
        self.shp_sel = -1
        self.list.redraw()
        self.sync()
        self.update()
        self.hist_ui()
        if self.cur() is not prev:
            self.fit()

    # ================================================================ 상태 반영
    def update(self):
        """계산값 글씨·목록·화면을 다시 그림"""
        it = self.cur()
        try:
            self.update_texts()
        except Exception:
            log_exc('update_texts')
        if it:
            self.fname.configure(text='%d/%d · %s · %s × %s px%s' % (self.doc.ci + 1, len(self.doc.items), it.name,
                                                                      format(it.w, ','), format(it.h, ','),
                                                                      (' · ' + it.note) if it.note else ''))
        else:
            self.fname.configure(text=tr('작업 파일 읽음: 원본 사진 추가 필요') if self.pending_proj else tr('사진을 추가해 시작'))
        self.list.redraw()
        self.update_counts()
        self.render_groups()
        self.render()
        self.schedule_commit()
        if self.lay_on:
            self.schedule_layout()
        self.schedule_save_settings()
        try:
            self.prev_btn.state(['!disabled'] if self.doc.ci > 0 else ['disabled'])
            self.next_btn.state(['!disabled'] if 0 <= self.doc.ci < len(self.doc.items) - 1 else ['disabled'])
        except Exception:
            pass

    def schedule_save_settings(self):
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(600, self.save_settings)

    def save_settings(self):
        self._save_job = None
        if not self.cfg:
            return
        s = {k: self.S[k] for k in D if k not in PER}
        g = self.G()
        for k in PER:
            s[k] = g[k]
        s['last'] = {'nm': self.doc.lastNm, 'unit': self.doc.lastUnit}
        save_json(os.path.join(self.cfg, 'settings.json'), s)
        save_json(os.path.join(self.cfg, 'ui.json'), self.ui)

    def on_close(self):
        try:
            self.ui['geom'] = self.root.geometry()
            self.save_settings()
        except Exception:
            pass
        self.root.destroy()

    # ================================================================ 알림·진행
    def toast(self, t):
        lb = self.toast_lb
        lb.configure(text=t)
        lb.place(relx=0.5, rely=1.0, y=-44, anchor='s')
        lb.lift()
        if getattr(self, '_toast_job', None):
            self.root.after_cancel(self._toast_job)
        self._toast_job = self.root.after(2600, lambda: self._toast_hide(lb))

    def _toast_hide(self, lb):
        self._toast_job = None
        try:
            if lb.winfo_exists():
                lb.place_forget()
        except tk.TclError:
            pass

    def show_progress(self, pc, text=None):
        if not self.prog.winfo_ismapped():
            self.prog_lb.pack(side='right', padx=(6, 0))
            self.prog.pack(side='right')
        self.prog['value'] = pc
        if text is not None:
            self.prog_lb.configure(text=text)

    def hide_progress(self):
        self.prog.pack_forget()
        self.prog_lb.pack_forget()

    def poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                kind = m[0]
                if kind == 'hq':
                    self.on_hq(m[1], m[2], m[3])
                elif kind == 'prog':
                    self.show_progress(m[1], m[2])
                elif kind == 'status':
                    self.show_progress(0, m[1])
                elif kind == 'loaded':
                    self.on_loaded(m[1], m[2], m[3])
                elif kind == 'loadfail':
                    self.load_fail += 1
                    self.toast(tr('열 수 없는 파일') + ': ' + os.path.basename(m[1]))
                elif kind == 'loaddone':
                    self.on_load_done()
                elif kind == 'detected':
                    self.on_detected(m[1], m[2])
                elif kind == 'saved':
                    self.on_saved(*m[1:])
                elif kind == 'layprev':
                    self.on_layprev(m[1], m[2], m[3])
                elif kind == 'present':
                    if self.present_win:
                        self.present_win.on_image(m[1], m[2])
                elif kind == 'call':
                    m[1]()
        except queue.Empty:
            pass
        except Exception:
            log_exc('poll')
        self.root.after(40, self.poll)

    # ================================================================ 스케일 감지·확인
    def redetect(self):
        it = self.cur()
        if not it:
            return
        if self.show == 'result':
            self.show = 'edit'
            self.sync()
        self.toast(tr('스케일바 찾는 중…'))

        def work():
            try:
                out = detect.run_detect(it, progress=lambda pc: self.q.put(('prog', pc, tr('스케일바 찾는 중'))))
                it.src.anal = None
                self.q.put(('detected', it, out))
            except Exception:
                log_exc('detect')
        threading.Thread(target=work, daemon=True).start()

    def on_detected(self, it, out):
        self.hide_progress()
        ok = detect.apply_detect(it, out.get('res'), out.get('s', 1.0))
        if it.meta:
            detect.apply_meta(it, it.meta)
        if it is self.cur():
            if ok:
                self.zoom_scale()
                self.toast(tr('스케일 감지') + ': ' + fmt(it.cal['px'], 2) + ' px')
            else:
                self.toast(tr('스케일바를 찾지 못함'))
            self.sync()
        self.update()
        self.commit()

    def confirm_cur(self, nxt):
        it = self.cur()
        if not it or not nmpp(it):
            return
        it.ok = True
        self.doc.lastNm, self.doc.lastUnit = it.cal['nm'], it.cal['unit']
        self.update()
        if nxt:
            items = self.doc.items
            j = next((i for i in range(self.doc.ci + 1, len(items)) if not items[i].ok), -1)
            if j >= 0:
                self.select(j)
            elif self.doc.ci < len(items) - 1:
                self.select(self.doc.ci + 1)
            else:
                self.fit()
                self.toast(tr('모든 이미지 확인 완료'))
        else:
            self.fit()

    # ================================================================ 저장
    def snapshot_for(self, items):
        """백그라운드 저장용 상태 복사본 (저장 중에 편집해도 섞이지 않게)"""
        doc2 = Doc.__new__(Doc)
        doc2.S = copy.deepcopy(self.doc.S)
        doc2.groups = copy.deepcopy(self.doc.groups)
        doc2.items = []
        doc2.ci = -1
        out = []
        for it in items:
            c = copy.copy(it)
            for k in ('cal', 'pos', 'r', 'adj', 'bd'):
                setattr(c, k, dict(getattr(it, k)))
            c.shapes = copy.deepcopy(it.shapes)
            out.append(c)
        doc2.items = out
        return doc2, out

    def out_name(self, it, doc=None):
        doc = doc or self.doc
        g = doc.G(it)
        u = doc.S['opt']['unit']
        ul = {'um': 'um', 'mm': 'mm'}.get(u, 'nm')
        b = safe_name(os.path.splitext(it.name or 'image')[0])
        r = geom.crop_rect(it, g, False)
        q = nmpp(it)
        o = geom.out_geom(it, g, doc.S)
        ext = {'png': 'png', 'tiff': 'tif', 'jpeg': 'jpg'}[doc.S['exp']['fmt']]
        name = b
        if not r['full']:
            name += '_crop%sx%s%s' % (fmt(nm_to(r['w'] * q, u), 1), fmt(nm_to(r['h'] * q, u), 1), ul)
        if r['deg']:
            name += '_rot' + fmt(r['deg'], 1)
        if g['bar'].get('show') is not False:
            name += '_sb' + fmt(nm_to(g['bar']['nm'], u), 2) + ul
        if doc.S['exp']['target']:
            name += '_%dpx' % o['W']
        return name + '.' + ext

    def ensure_out_dir(self):
        d = self.ui.get('outDir') or ''
        if d and os.path.isdir(d):
            return d
        return self.pick_out_dir()

    def pick_out_dir(self):
        d = filedialog.askdirectory(parent=self.root, title=tr('저장할 폴더 선택'),
                                    initialdir=self.ui.get('outDir') or self.ui.get('lastDir') or None)
        if d:
            self.ui['outDir'] = d
            self.save_settings()
            self.sync()
        return d or ''

    def save_one(self):
        it = self.cur()
        if not it or not nmpp(it):
            return self.toast(tr('먼저 보정 필요'))
        self.run_save([it], False)

    def save_all(self):
        ready = [x for x in self.doc.items if nmpp(x)]
        if not ready:
            return self.toast(tr('보정된 이미지 없음'))
        unchecked = sum(1 for x in ready if not x.ok)
        if unchecked and time.time() - self.arm_all > 6:
            self.arm_all = time.time()
            return self.toast(tr('스케일 값 확인 안 된 이미지가 %d장 있음. 다시 누르면 그대로 저장됨.') % unchecked)
        self.arm_all = 0
        self.run_save(ready, True)

    def run_save(self, items, tsv):
        if self.saving:
            return self.toast(tr('저장 중…'))
        d = self.ensure_out_dir()
        if not d:
            return self.toast(tr('저장 폴더를 선택하지 않음'))
        doc2, its = self.snapshot_for(items)
        self.saving = True

        def work():
            done, fail, used = [], [], set()
            for n, it in enumerate(its):
                try:
                    name = self.out_name(it, doc2)
                    base, ext = os.path.splitext(name)
                    k = 2
                    while name.lower() in used:
                        name = '%s_%d%s' % (base, k, ext)
                        k += 1
                    used.add(name.lower())
                    path = unique_path(d, name)
                    self.q.put(('prog', 0, '%d/%d %s' % (n + 1, len(its), os.path.basename(path))))
                    img, o = pixels.compose_output(it, doc2)
                    pixels.save_image(img, path, doc2.S['exp'], o['q'], it.src,
                                      progress=lambda pc: self.q.put(('prog', pc, None)))
                    done.append((it, path, o))
                except Exception as ex:
                    log_exc('save ' + it.name)
                    fail.append((it, str(ex)))
            if tsv and done:
                try:
                    self.write_tsv(d, done, doc2)
                except Exception:
                    log_exc('tsv')
            self.q.put(('saved', done, fail, d))
        threading.Thread(target=work, daemon=True).start()

    def write_tsv(self, d, done, doc):
        S = doc.S
        lines = ['file\tscale_px\tscale_value\tnm_per_px\tcrop_center_x\tcrop_center_y\trotation_deg\tinterpolation\t'
                 'crop_w_px\tcrop_h_px\tcrop_w_um\tcrop_h_um\tout_w_px\tout_h_px\tout_nm_per_px\tscale_factor\t'
                 'upscale_method\tdpi\tformat\tbar_um\tbar_px\tgroup\tbrightness\tcontrast\tchecked\tsource']
        for it, path, o in done:
            r, q = o['r'], nmpp(it)
            g = doc.G(it)
            bar_on = g['bar'].get('show') is not False
            lines.append('\t'.join(str(x) for x in [
                os.path.basename(path), fmt(it.cal['px'], 2), '%s %s' % (it.cal['nm'], it.cal['unit']), fmt(q, 5),
                fmt(r['cx'], 1), fmt(r['cy'], 1), fmt(r['deg'], 1),
                ('bicubic' if r['deg'] % 90 else 'none'), r['w'], r['h'], fmt(r['w'] * q / 1000, 3),
                fmt(r['h'] * q / 1000, 3), o['W'], o['H'], fmt(o['q'], 5), fmt(o['f'], 4),
                'none' if o['f'] == 1 else S['exp']['interp'], S['exp']['dpi'], S['exp']['fmt'],
                fmt(g['bar']['nm'] / 1000, 4) if bar_on else '', geom.bar_px(g['bar'], o['q']) if bar_on else '',
                g['name'], it.adj.get('b', 0), it.adj.get('c', 0), 'yes' if it.ok else 'no', it.path]))
        p = unique_path(d, 'scale_info.tsv')
        with open(p, 'w', encoding='utf-8-sig', newline='\n') as f:
            f.write('\n'.join(lines) + '\n')

    def on_saved(self, done, fail, d):
        self.saving = False
        self.hide_progress()
        if fail:
            messagebox.showwarning(tr('저장'), tr('저장하지 못한 파일') + ':\n' + '\n'.join('%s (%s)' % (it.name, e) for it, e in fail),
                                   parent=self.root)
        if done:
            self.toast(tr('%d개 파일 저장함') % len(done) + ': ' + d)

    # ================================================================ 기타
    def open_folder(self):
        d = filedialog.askdirectory(parent=self.root, title=tr('사진이 있는 폴더 선택 (하위 폴더 포함)'),
                                    initialdir=self.ui.get('lastDir') or None)
        if d:
            self.ui['lastDir'] = d
            self.load_files([d])
