"""설정 창, 사진 정보(이름·메모), 사진 추가(여러 폴더), 작업 파일, 발표 모드"""
import os
import time
import json
import threading
import webbrowser

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np

from .util import clamp, fmt, log_exc, app_version, load_json, save_json
from .i18n import tr, set_lang, LANGS
from .widgets import Seg
from .model import nmpp
from . import imgsrc, pixels, draw, geom

REPO = 'github.com/gkdl990618/large-micrograph-editor'


class DialogsMixin:
    # ================================================================ 설정
    def open_settings(self):
        P = self.P
        w = tk.Toplevel(self.root)
        w.title(tr('설정'))
        w.configure(background=P['panel'])
        w.transient(self.root)
        w.resizable(False, False)
        f = ttk.Frame(w, padding=16)
        f.pack(fill='both', expand=True)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, image=self.ic['globe'], text=' ' + tr('언어'), compound='left').grid(row=0, column=0, sticky='w', pady=6)
        cb = ttk.Combobox(f, values=[n for _, n in LANGS], state='readonly', width=14)
        cb.current([c for c, _ in LANGS].index(self.ui['lang']) if self.ui['lang'] in [c for c, _ in LANGS] else 0)
        cb.grid(row=0, column=1, sticky='w', padx=8)

        def on_lang(e):
            self.ui['lang'] = LANGS[cb.current()][0]
            set_lang(self.ui['lang'])
            w.destroy()
            self.rebuild()
            self.root.after(50, self.open_settings)
        cb.bind('<<ComboboxSelected>>', on_lang)
        ttk.Label(f, image=self.ic['half'], text=' ' + tr('화면 모드'), compound='left').grid(row=1, column=0, sticky='w', pady=6)

        def on_theme(v):
            self.ui['theme'] = v
            w.destroy()
            self.rebuild()
            self.root.after(50, self.open_settings)
        sg = Seg(f, [('auto', '자동', None), ('light', '라이트', None), ('dark', '다크', None)], on_theme)
        sg.grid(row=1, column=1, sticky='w', padx=8)
        sg.set(self.ui['theme'])
        ttk.Separator(f).grid(row=2, column=0, columnspan=2, sticky='ew', pady=10)
        ttk.Label(f, text=tr('빠른 읽기 캐시'), style='H.TLabel').grid(row=3, column=0, columnspan=2, sticky='w')
        keep = {it.src.key for it in self.doc.items}
        fs = imgsrc.cache_files()
        used = sum(x[1] for x in fs if x[3] in keep)
        free = sum(x[1] for x in fs if x[3] not in keep)
        cache_lb = ttk.Label(f, text=imgsrc.cache_dir() + '\n' + tr('지울 수 있음 %.2f GB · 사용 중 %.2f GB') % (free / 1e9, used / 1e9),
                             style='Small.TLabel', wraplength=380, justify='left')
        cache_lb.grid(row=4, column=0, columnspan=2, sticky='w', pady=4)
        ttk.Button(f, text=tr('캐시 정리'), command=lambda: (self.clear_cache(), w.destroy())).grid(row=5, column=0, sticky='w')
        ttk.Label(f, text=tr('압축 TIFF를 빠르게 열기 위해 만든 파일. 지우면 다음에 그 사진을 열 때 다시 만듦 (원본은 그대로).'),
                  style='Small.TLabel', wraplength=380, justify='left').grid(row=6, column=0, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Separator(f).grid(row=7, column=0, columnspan=2, sticky='ew', pady=10)
        ttk.Label(f, image=self.ic['info'], text=' ' + tr('프로그램 정보'), compound='left', style='H.TLabel').grid(row=8, column=0, columnspan=2, sticky='w')
        v, d = app_version()
        info = [(tr('프로그램'), tr('대용량 현미경 사진 편집기') + ('' if self.ui['lang'] == 'en' else ' (Large Micrograph Editor)')),
                (tr('버전'), ('v' + v if v[:1].isdigit() else v) + (' (%s)' % d if d else '')),
                (tr('만든 사람'), 'Yoo Donghyeon')]
        for i, (a, b) in enumerate(info):
            ttk.Label(f, text=a, style='Mute.TLabel').grid(row=9 + i, column=0, sticky='w', pady=1)
            ttk.Label(f, text=b).grid(row=9 + i, column=1, sticky='w', padx=8)
        ttk.Label(f, text=tr('저장소'), style='Mute.TLabel').grid(row=12, column=0, sticky='w', pady=1)
        lk = tk.Label(f, text=REPO, foreground=P['acc'], background=P['panel'], cursor='hand2', font=P['font'])
        lk.grid(row=12, column=1, sticky='w', padx=8)
        lk.bind('<Button-1>', lambda e: webbrowser.open('https://' + REPO))
        ttk.Label(f, text='© 2026 Yoo Donghyeon', style='Small.TLabel').grid(row=13, column=0, columnspan=2, sticky='w', pady=(8, 0))
        ttk.Button(f, text=tr('닫기'), command=w.destroy).grid(row=14, column=1, sticky='e', pady=(10, 0))
        w.bind('<Escape>', lambda e: w.destroy())
        w.update_idletasks()
        x = self.root.winfo_rootx() + 60
        y = self.root.winfo_rooty() + 60
        w.geometry('+%d+%d' % (x, y))
        w.focus_set()

    def rebuild(self):
        """언어·화면 모드가 바뀌면 화면을 다시 만듦 (편집 상태는 그대로)"""
        self.proxy_imgs = {}
        self.hq = {}
        try:
            self.list.thumbs = {}
        except Exception:
            pass
        self.save_settings()
        self.build_all()
        self.root.after(30, self.fit)

    def clear_cache(self):
        keep = {it.src.key for it in self.doc.items}
        fs = imgsrc.cache_files()
        free = [x for x in fs if x[3] not in keep]
        if not free:
            messagebox.showinfo(tr('캐시 정리'), tr('지울 캐시가 없음'), parent=self.root)
            return
        tot = sum(x[1] for x in free)
        if not messagebox.askyesno(tr('캐시 정리'), tr('지금 열려 있지 않은 사진의 캐시 %.2f GB(%d개)를 지울까요?') % (tot / 1e9, len(free)),
                                   parent=self.root):
            return
        n = 0
        for x in free:
            try:
                os.remove(x[2])
                n += 1
            except OSError:
                pass
        self.toast(tr('캐시 %d개 삭제') % n)

    # ================================================================ 사진 이름·메모
    def open_memo(self, it, x, y, focus_name=False):
        P = self.P
        w = tk.Toplevel(self.root)
        w.title(tr('사진 정보'))
        w.transient(self.root)
        w.configure(background=P['panel'])
        f = ttk.Frame(w, padding=12)
        f.pack(fill='both', expand=True)
        ttk.Label(f, text=tr('이름'), style='Mute.TLabel').pack(anchor='w')
        nv = tk.StringVar(value=it.name)
        ne = ttk.Entry(f, textvariable=nv, width=40)
        ne.pack(fill='x', pady=(0, 6))
        ttk.Label(f, text=tr('메모'), style='Mute.TLabel').pack(anchor='w')
        ta = tk.Text(f, width=40, height=5, background=P['soft'], foreground=P['ink'], insertbackground=P['ink'],
                     relief='flat', font=P['font'], wrap='word')
        ta.insert('1.0', it.memo or '')
        ta.pack(fill='both', expand=True)
        bf = ttk.Frame(f)
        bf.pack(fill='x', pady=(8, 0))

        def close(save, clear=False):
            if save:
                v = '' if clear else ta.get('1.0', 'end').rstrip()
                nm = nv.get().strip() or it.orig or it.name
                ch = False
                if v != (it.memo or ''):
                    it.memo = v
                    ch = True
                if nm != it.name:
                    it.name = nm
                    ch = True
                if ch:
                    self.update()
                    self.commit()
            w.destroy()
        ttk.Button(bf, text=tr('저장'), style='Pri.TButton', command=lambda: close(True)).pack(side='left')
        ttk.Button(bf, text=tr('지우기'), command=lambda: close(True, True)).pack(side='left', padx=6)
        ttk.Button(bf, text=tr('취소'), command=lambda: close(False)).pack(side='right')
        ttk.Label(f, text=tr('이름은 저장 파일 이름에도 쓰임 · Enter: 저장 · Shift+Enter: 줄바꿈 · Esc: 취소'),
                  style='Small.TLabel').pack(anchor='w', pady=(6, 0))
        ne.bind('<Return>', lambda e: close(True))

        def on_ret(e):
            if e.state & 0x1:
                return
            close(True)
            return 'break'
        ta.bind('<Return>', on_ret)
        w.bind('<Escape>', lambda e: close(False))
        w.geometry('+%d+%d' % (max(0, x - 20), max(0, y - 20)))
        (ne if focus_name else ta).focus_set()
        if focus_name:
            ne.select_range(0, 'end')

    # ================================================================ 사진 추가 (여러 폴더에서 담기)
    def add_dialog(self):
        PickDialog(self)

    def ask_files(self, parent):
        ps = filedialog.askopenfilenames(parent=parent, title=tr('사진 선택 (Ctrl/Shift로 여러 장 선택)'),
                                         initialdir=self.ui.get('lastDir') or None,
                                         filetypes=[(tr('이미지'), ' '.join('*' + e for e in imgsrc.IMG_EXT)), (tr('모든 파일'), '*.*')])
        ps = list(parent.tk.splitlist(ps)) if ps else []
        if ps:
            self.ui['lastDir'] = os.path.dirname(ps[0])
        return ps

    # ================================================================ 작업 파일
    def proj_save(self):
        if not self.doc.items:
            return self.toast(tr('저장할 사진 없음'))
        name = 'micrograph_%s_%s.lmeproj' % (tr('작업'), time.strftime('%Y%m%d_%H%M'))
        p = filedialog.asksaveasfilename(parent=self.root, title=tr('작업 저장'), defaultextension='.lmeproj', initialfile=name,
                                         initialdir=self.ui.get('outDir') or self.ui.get('lastDir') or None,
                                         filetypes=[(tr('작업 파일'), '*.lmeproj')])
        if not p:
            return
        if save_json(p, self.doc.project()):
            self.toast(tr('작업 저장함') + ': ' + os.path.basename(p))
        else:
            messagebox.showerror(tr('작업 저장'), tr('작업 파일을 저장하지 못함'), parent=self.root)

    def proj_open(self, path=None):
        if not path:
            path = filedialog.askopenfilename(parent=self.root, title=tr('작업 열기'),
                                              initialdir=self.ui.get('lastDir') or None,
                                              filetypes=[(tr('작업 파일'), '*.lmeproj'), (tr('모든 파일'), '*.*')])
        if not path:
            return
        P = load_json(path)
        if not P or P.get('type') != 'project' or not isinstance(P.get('items'), list):
            messagebox.showerror(tr('작업 열기'), tr('이 프로그램의 작업 파일이 아님'), parent=self.root)
            return
        if self.doc.items and not messagebox.askyesno(tr('작업 열기'), tr('지금 열려 있는 사진을 닫고 작업 파일을 열까요?'), parent=self.root):
            return
        doc = self.doc
        doc.items = []
        doc.ci = -1
        doc.sel = set()
        self.proxy_imgs = {}
        doc.load_settings(P)
        items = [dict(x, idx=i, done=False) for i, x in enumerate(P['items'])]
        self.pending_proj = {'items': items, 'current': P.get('current', 0)}
        base = os.path.dirname(path)
        found, missing = [], []
        for x in items:
            p = x.get('path') or ''
            if p and os.path.isfile(p):
                found.append(p)
                continue
            alt = os.path.join(base, os.path.basename(p or x.get('orig') or x['name']))
            if os.path.isfile(alt):
                x['path'] = alt
                found.append(alt)
            else:
                missing.append(x)
        if missing:
            if messagebox.askyesno(tr('작업 열기'), tr('원본 사진 %d장을 원래 위치에서 찾지 못함. 사진이 있는 폴더를 지정할까요?') % len(missing),
                                   parent=self.root):
                d = filedialog.askdirectory(parent=self.root, title=tr('원본 사진이 있는 폴더 선택 (하위 폴더 포함)'))
                if d:
                    idx = {}
                    for dp, dn, fn in os.walk(d):
                        for f in fn:
                            idx.setdefault(f.lower(), os.path.join(dp, f))
                    for x in missing:
                        nm = os.path.basename(x.get('path') or x.get('orig') or x['name']).lower()
                        if nm in idx:
                            x['path'] = idx[nm]
                            found.append(idx[nm])
        doc.reset_hist()
        self.list.redraw()
        self.sync()
        self.update()
        if found:
            self.load_files(found)
        else:
            self.finish_proj()

    def finish_proj(self):
        P = self.pending_proj
        doc = self.doc
        doc.items.sort(key=lambda it: it.restored if it.restored is not None else 1e9)
        left = [x for x in P['items'] if not x.get('done')] if P else []
        k = next((i for i, it in enumerate(doc.items) if it.restored == (P['current'] if P else 0)), 0)
        self.pending_proj = None
        doc.reset_hist()
        if doc.items:
            doc.ci = -1
            self.select(k)
        self.commit()
        n = len(doc.items)
        msg = tr('작업 복원함: %d장') % n
        if left:
            msg += ' · ' + tr('찾지 못한 사진 %d장') % len(left) + ': ' + ', '.join(x['name'] for x in left)
            messagebox.showwarning(tr('작업 열기'), msg, parent=self.root)
        self.toast(msg)

    # ================================================================ 발표 모드
    def open_present(self):
        items = [it for it in self.doc.items]
        if not items:
            return self.toast(tr('사진 없음'))
        self.present_win = Present(self, items, max(0, self.doc.ci))


class PickDialog(tk.Toplevel):
    """사진 담기: 여러 폴더에서 골라 목록에 모은 뒤 한 번에 불러옴"""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        P = app.P
        self.title(tr('사진 추가'))
        self.geometry('780x430')
        self.configure(background=P['panel'])
        self.transient(app.root)
        self.paths = []
        top = ttk.Frame(self, padding=(10, 10, 10, 4))
        top.pack(fill='x')
        ttk.Button(top, text=tr('사진 고르기 (여러 장 선택 가능)'), style='Pri.TButton', command=self.pick).pack(side='left')
        ttk.Button(top, text=tr('폴더째 담기'), command=self.pick_dir).pack(side='left', padx=6)
        ttk.Button(top, text=tr('선택 항목 빼기'), command=self.remove).pack(side='left')
        ttk.Button(top, text=tr('모두 비우기'), command=self.clear).pack(side='left', padx=6)
        self.lb = tk.Listbox(self, selectmode='extended', activestyle='none', background=P['soft'], foreground=P['ink'],
                             selectbackground=P['acc'], selectforeground=P['accink'], relief='flat', font=P['font'])
        self.lb.pack(fill='both', expand=True, padx=10)
        self.lb.bind('<Delete>', lambda e: self.remove())
        bot = ttk.Frame(self, padding=10)
        bot.pack(fill='x')
        self.info = tk.StringVar()
        ttk.Label(bot, textvariable=self.info, style='Mute.TLabel').pack(side='left')
        ttk.Button(bot, text=tr('취소'), command=self.destroy).pack(side='right')
        self.ok = ttk.Button(bot, text=tr('불러오기'), style='Pri.TButton', command=self.done)
        self.ok.pack(side='right', padx=6)
        try:
            from tkinterdnd2 import DND_FILES
            for w in (self, self.lb):
                w.drop_target_register(DND_FILES)
                w.dnd_bind('<<Drop>>', self.on_drop)
            self.dnd = True
        except Exception:
            self.dnd = False
        self.refresh()
        self._pick_job = self.after(50, self._auto_pick)

    def _auto_pick(self):
        self._pick_job = None
        if self.winfo_exists():
            self.pick()

    def destroy(self):
        if getattr(self, '_pick_job', None):
            try:
                self.after_cancel(self._pick_job)
            except Exception:
                pass
            self._pick_job = None
        super().destroy()

    def add(self, ps):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        have = {os.path.normcase(os.path.abspath(p)) for p in self.paths}
        files, projs = self.app.expand_paths(ps)
        for p in files:
            k = os.path.normcase(os.path.abspath(p))
            if k not in have:
                have.add(k)
                self.paths.append(p)
        self.refresh()

    def pick(self):
        ps = self.app.ask_files(self)
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self.add(ps)
        self.lift()

    def pick_dir(self):
        d = filedialog.askdirectory(parent=self, title=tr('폴더 선택 (하위 폴더의 사진까지 담음)'),
                                    initialdir=self.app.ui.get('lastDir') or None)
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if d:
            self.app.ui['lastDir'] = d
            self.add([d])
        self.lift()

    def on_drop(self, e):
        self.add(self.tk.splitlist(e.data))
        return e.action

    def remove(self):
        for i in sorted(self.lb.curselection(), reverse=True):
            del self.paths[i]
        self.refresh()

    def clear(self):
        self.paths = []
        self.refresh()

    def refresh(self):
        self.lb.delete(0, 'end')
        for p in self.paths:
            self.lb.insert('end', '%s    (%s)' % (os.path.basename(p), os.path.dirname(p)))
        nd = len({os.path.dirname(p) for p in self.paths})
        self.info.set(tr('담은 사진 %d장 (폴더 %d곳)') % (len(self.paths), nd) +
                      ('  ·  ' + tr('탐색기에서 이 창으로 끌어다 놓아도 담김') if self.dnd else ''))
        self.ok.configure(text=tr('불러오기 (%d장)') % len(self.paths))

    def done(self):
        ps = list(self.paths)
        self.destroy()
        if ps:
            self.app.load_files(ps)


class Present(tk.Toplevel):
    """발표 모드: 결과 화면을 전체 화면으로 한 장씩"""

    def __init__(self, app, items, i):
        super().__init__(app.root)
        self.app, self.items, self.i = app, items, i
        self.configure(background='black')
        try:
            self.attributes('-fullscreen', True)
        except tk.TclError:
            self.geometry('%dx%d+0+0' % (self.winfo_screenwidth(), self.winfo_screenheight()))
        self.cv = tk.Canvas(self, background='black', highlightthickness=0)
        self.cv.pack(fill='both', expand=True)
        self.img_item = self.cv.create_image(0, 0, anchor='center')
        self.txt = self.cv.create_text(0, 0, anchor='se', fill='#6b7280', font=app.P['font'])
        self.cache = {}
        self.photo = None
        for k in ('<Escape>', '<q>'):
            self.bind(k, lambda e: self.close())
        for k in ('<Right>', '<Down>', '<space>', '<Next>'):
            self.bind(k, lambda e: self.go(1))
        for k in ('<Left>', '<Up>', '<BackSpace>', '<Prior>'):
            self.bind(k, lambda e: self.go(-1))
        self.bind('<Home>', lambda e: self.go(-10 ** 6))
        self.bind('<End>', lambda e: self.go(10 ** 6))
        self.cv.bind('<Button-1>', lambda e: self.go(1 if e.x > self.cv.winfo_width() / 2 else -1))
        self.cv.bind('<Configure>', lambda e: self.show())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.focus_force()

    def close(self):
        self.app.present_win = None
        self.destroy()

    def go(self, d):
        self.i = clamp(self.i + d, 0, len(self.items) - 1)
        self.show()

    def key(self, it, W, H):
        return repr((it.id, W, H, self.app.cell_key(it, 0)))

    def show(self):
        W, H = max(100, self.cv.winfo_width()), max(100, self.cv.winfo_height())
        it = self.items[self.i]
        k = self.key(it, W, H)
        a = self.cache.get(k)
        if a is None:
            a, o = pixels.output_preview(it, self.app.doc, W, H, hq=False)
            doc2, its = self.app.snapshot_for([it])

            def work():
                try:
                    b, _ = pixels.output_preview(its[0], doc2, W, H, hq=True)
                    self.app.q.put(('present', k, b))
                except Exception:
                    log_exc('present')
            threading.Thread(target=work, daemon=True).start()
        self.paint(a, W, H)
        self.cur_key = k

    def on_image(self, k, a):
        self.cache[k] = a
        if getattr(self, 'cur_key', None) == k:
            W, H = max(100, self.cv.winfo_width()), max(100, self.cv.winfo_height())
            self.paint(a, W, H)

    def paint(self, a, W, H):
        rgb = np.ascontiguousarray(a[:, :, :3])
        self.photo = tk.PhotoImage(data=b'P6\n%d %d\n255\n' % (a.shape[1], a.shape[0]) + rgb.tobytes(), format='ppm')
        self.cv.coords(self.img_item, W / 2, H / 2)
        self.cv.itemconfigure(self.img_item, image=self.photo)
        self.cv.coords(self.txt, W - 12, H - 10)
        self.cv.itemconfigure(self.txt, text='%d / %d  ·  %s' % (self.i + 1, len(self.items), self.items[self.i].name))
