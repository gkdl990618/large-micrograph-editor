"""레이아웃 편집: 여러 사진을 격자로 나열하고 패널 라벨(a, b, c…)과 바깥 글씨를 넣어 한 장으로 저장"""
import os
import time
import math
import threading

import tkinter as tk
from tkinter import ttk, messagebox

import numpy as np
import skia

from .util import clamp, fmt, js_round, log_exc, unique_path
from .i18n import tr
from .model import nmpp, CAP0, FONTS
from .widgets import ScrollFrame, Seg, row, note
from . import geom, draw, pixels

CAP_POS = [('br', '아래 오른쪽 (사진 바깥)'), ('bc', '아래 가운데 (사진 바깥)'), ('bl', '아래 왼쪽 (사진 바깥)'),
           ('tl', '위 왼쪽 (사진 바깥)'), ('tc', '위 가운데 (사진 바깥)'), ('tr', '위 오른쪽 (사진 바깥)'),
           ('xy', '직접 (끌기·정렬 버튼)')]
CELL_MAX = 900


class LayoutMixin:
    def lay_items(self):
        return [it for it in self.doc.items if nmpp(it) and it.lay]

    def build_laypane(self, parent):
        P = self.P
        self.lay_cache = {}
        self.lay_pending = set()
        self.lay_view = None
        self.lay_drag = None
        self.lay_freeze = None
        self.cap_ref = 'grp'
        self._lay_job = None
        hd = ttk.Frame(parent, padding=(10, 6))
        hd.grid(row=0, column=0, sticky='ew')
        ttk.Label(hd, text=tr('레이아웃'), style='H.TLabel').pack(side='left')
        self.lay_count = ttk.Label(hd, style='Small.TLabel')
        self.lay_count.pack(side='left', padx=6)
        pw = ttk.PanedWindow(parent, orient='vertical')
        pw.grid(row=1, column=0, sticky='nsew')
        self.lay_cv = tk.Canvas(pw, background=P['stage'], highlightthickness=0, bd=0, height=360, takefocus=1)
        pw.add(self.lay_cv, weight=3)
        sf = ScrollFrame(pw, P)
        pw.add(sf, weight=4)
        f = sf.inner
        f.columnconfigure(1, weight=1)
        self.lay_img_item = self.lay_cv.create_image(0, 0, anchor='nw')
        self.lay_cv.bind('<Configure>', lambda e: self.schedule_layout(0))
        self.lay_cv.bind('<ButtonPress-1>', self.lay_press)
        self.lay_cv.bind('<B1-Motion>', self.lay_motion)
        self.lay_cv.bind('<ButtonRelease-1>', self.lay_release)
        self.lay_cv.bind('<Motion>', self.lay_hover)
        self.lay_out = ttk.Label(f, text='', style='Out.TLabel', wraplength=480, justify='left')
        self.lay_out.grid(row=0, column=0, columnspan=2, sticky='ew', pady=4)
        r = row(f, '열 수', 1)
        self.b_num(r, 'lay.cols', 5).pack(side='left')
        ttk.Label(r, text=tr('열'), style='Mute.TLabel').pack(side='left', padx=4)
        r = row(f, '열 간격 / 행 간격', 2)
        self.b_num(r, 'lay.gapX', 6).pack(side='left')
        self.b_num(r, 'lay.gapY', 6).pack(side='left', padx=4)
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left')
        r = row(f, '배경색', 3)
        self.b_color(r, 'lay.bg').pack(side='left')
        self.h2(f, '패널 라벨', 4)
        self.b_chk(f, 'lay.label', '라벨 표시 (a, b, c…)').grid(row=5, column=0, columnspan=2, sticky='w', pady=3)
        r = row(f, '형식', 6)
        self.b_seg(r, 'lay.lstyle', [('a', 'a', None), ('A', 'A', None), ('(a)', '(a)', None), ('a)', 'a)', None)]).pack(side='left')
        r = row(f, '위치', 7)
        self.b_seg(r, 'lay.lpos', [('tl', '', self.ic['ctl']), ('tr', '', self.ic['ctr']), ('bl', '', self.ic['cbl'])],
                   style='Ico.TButton', on_style='OnIco.TButton').pack(side='left')
        r = row(f, '크기 / 색', 8)
        self.b_num(r, 'lay.lsize', 5).pack(side='left')
        ttk.Label(r, text='%', style='Mute.TLabel').pack(side='left', padx=4)
        self.b_color(r, 'lay.lcolor').pack(side='left', padx=4)
        r = row(f, '글꼴', 9)
        self.b_combo(r, 'lay.lfont', [(x, x) for x in FONTS], 16).pack(side='left')
        self.b_chk(f, 'lay.lbold', '굵게').grid(row=10, column=0, columnspan=2, sticky='w', pady=3)
        note(f, '라벨 크기는 칸 가로 대비 %임.', 11)
        self.cap_count = self.h2(f, '바깥 글씨', 12)
        self.cap_chips = ttk.Frame(f)
        self.cap_chips.grid(row=13, column=0, columnspan=2, sticky='ew')
        bf = ttk.Frame(f)
        bf.grid(row=14, column=0, columnspan=2, sticky='w', pady=3)
        ttk.Button(bf, image=self.ic['plus'], style='Ico.TButton', command=self.cap_add).pack(side='left')
        self.cap_del_btn = ttk.Button(bf, image=self.ic['trash'], style='Ico.TButton', command=self.cap_del)
        self.cap_del_btn.pack(side='left', padx=4)
        r = row(f, '내용', 15)
        self.cap_text_entry = self.b_text(r, 'cap.text', 30)
        self.cap_text_entry.pack(side='left', fill='x', expand=True)
        r = row(f, '위치', 16)
        self.b_combo(r, 'cap.pos', CAP_POS, 26).pack(side='left')
        r = row(f, '정렬 기준', 17)
        self.cap_ref_seg = Seg(r, [('grp', '사진 묶음 전체', None), ('cell', '선택한 사진', None)], self.set_cap_ref)
        self.cap_ref_seg.pack(side='left')
        self.cap_ref_seg.set('grp')
        r = row(f, '정렬', 18)
        for a in ('l', 'c', 'r', 't', 'm', 'b'):
            ttk.Button(r, image=self.ic['a' + a], style='Ico.TButton', command=lambda a=a: self.cap_align(a)).pack(side='left', padx=(0, 2))
        r = row(f, '크기 / 색', 19)
        self.b_num(r, 'cap.size', 5).pack(side='left')
        ttk.Label(r, text='%', style='Mute.TLabel').pack(side='left', padx=4)
        self.b_color(r, 'cap.color').pack(side='left', padx=4)
        r = row(f, '사진과 간격', 20)
        self.b_num(r, 'cap.gap', 6).pack(side='left')
        ttk.Label(r, text='px', style='Mute.TLabel').pack(side='left', padx=4)
        r = row(f, '글꼴', 21)
        self.b_combo(r, 'cap.font', [(x, x) for x in FONTS], 16).pack(side='left')
        r = ttk.Frame(f)
        r.grid(row=22, column=0, columnspan=2, sticky='w')
        self.b_chk(r, 'cap.bold', '굵게').pack(side='left')
        self.b_chk(r, 'cap.ital', '기울임').pack(side='left', padx=10)
        note(f, '레이아웃 창에서 글씨를 끌면 직접 위치로 바뀌고, 사진 가장자리·가운데·간격 위치에 가까이 가면 자동으로 맞춰짐 (Alt를 누른 채 끌면 자유롭게). 정렬 버튼은 기준(사진 묶음 전체 또는 선택한 사진) 안쪽에 “사진과 간격”만큼 띄워 맞춤. 크기는 칸 가로 대비 %임.', 23, wrap=480)
        self.lay_sel_lb = self.h2(f, '선택한 사진', 24)
        bf = ttk.Frame(f)
        bf.grid(row=25, column=0, columnspan=2, sticky='w', pady=3)
        self.lay_rm = ttk.Button(bf, image=self.ic['minus'], text='', compound='left', command=lambda: self.lay_inout(False))
        self.lay_rm.pack(side='left')
        self.lay_add = ttk.Button(bf, image=self.ic['plus'], text='', compound='left', command=lambda: self.lay_inout(True))
        self.lay_add.pack(side='left', padx=4)
        note(f, 'Ctrl+클릭으로 하나씩, Shift+클릭으로 사이의 사진을 모두 선택. 레이아웃 창과 이미지 목록 모두 가능. 빠진 사진은 이미지 목록에서 골라 다시 넣음.', 26, wrap=480)
        bf = ttk.Frame(f)
        bf.grid(row=27, column=0, columnspan=2, sticky='w', pady=(8, 4))
        self.lay_save_btn2 = ttk.Button(bf, text=tr('레이아웃 저장'), style='Pri.TButton', command=self.save_layout)
        self.lay_save_btn2.pack(side='left')
        note(f, '레이아웃은 6. 내보내기의 해상도·형식·저장 폴더 설정을 따름. 각 칸은 그 사진의 출력(스케일바 포함)을 칸 가로에 맞춰 새로 그림.', 28, wrap=480)

    # ---------------------------------------------------------------- 켜기·끄기
    def toggle_layout(self):
        self.lay_on = not self.lay_on
        if self.lay_on:
            self.panel.grid_remove()
            self.laypane.grid(row=0, column=4, sticky='ns')
            self.lay_btn.configure(text=tr('레이아웃 닫기'), style='On.TButton')
        else:
            self.laypane.grid_remove()
            self.panel.grid(row=0, column=4, sticky='ns')
            self.lay_btn.configure(text=tr('레이아웃 편집'), style='TButton')
        self.pnl_edge.configure(text='›')
        self.root.after(30, self.fit)
        self.sync()
        self.update()
        if self.lay_on:
            self.schedule_layout(0)

    def sync_lay(self):
        caps = self.S['lay'].get('caps') or []
        self.doc.cap_sel = clamp(self.doc.cap_sel, 0, max(0, len(caps) - 1))
        for w in self.cap_chips.winfo_children():
            w.destroy()
        self.cap_count.configure(text=('%d' % len(caps)) if caps else '')
        if not caps:
            ttk.Label(self.cap_chips, text=tr('글씨 없음. “글씨 추가”를 누르거나 아래 내용을 입력하면 생김.'), style='Small.TLabel',
                      wraplength=480).pack(anchor='w')
        for k, c in enumerate(caps):
            t = '%d. %s' % (k + 1, (c.get('text') or '').strip() or tr('(빈 글씨)'))
            ttk.Button(self.cap_chips, text=t[:40], style='On.TButton' if k == self.doc.cap_sel else 'TButton',
                       command=lambda k=k: self.cap_pick(k)).pack(anchor='w', pady=1)
        self.cap_del_btn.state(['!disabled'] if caps else ['disabled'])

    def cap_pick(self, k):
        self.doc.cap_sel = k
        self.sync()
        self.draw_layout_preview()

    def cap_add(self):
        L = self.S['lay']
        base = self.cur_cap() or CAP0
        c = dict(CAP0)
        for k in ('size', 'color', 'gap', 'font', 'bold', 'ital'):
            c[k] = base.get(k, CAP0[k])
        L['caps'].append(c)
        self.doc.cap_sel = len(L['caps']) - 1
        self.sync()
        self.update()
        self.cap_text_entry.focus_set()

    def cap_del(self):
        L = self.S['lay']
        if not L['caps']:
            return
        L['caps'].pop(self.doc.cap_sel)
        self.doc.cap_sel = max(0, self.doc.cap_sel - 1)
        self.sync()
        self.update()

    def set_cap_ref(self, v):
        self.cap_ref = v
        self.cap_ref_seg.set(v)

    def cap_align(self, a):
        G = geom.lay_geom(self.lay_items(), self.doc)
        if not G:
            return self.toast(tr('보정된 사진 없음'))
        C = next((C for C in G['caps'] if C['i'] == self.doc.cap_sel), None)
        if not C:
            return self.toast(tr('먼저 바깥 글씨 내용을 입력해야 함'))
        cell = next((c for c in G['cells'] if c['it'] is self.cur()), None) if self.cap_ref == 'cell' else None
        if self.cap_ref == 'cell' and not cell:
            self.toast(tr('선택한 사진이 레이아웃에 없어 사진 묶음 전체에 맞춤'))
        B = ({'x': cell['x'] - G['ox'], 'y': cell['y'] - G['oy'], 'w': cell['w'], 'h': cell['h']} if cell
             else {'x': 0, 'y': 0, 'w': G['gW'], 'h': G['gH']})
        g = C['gap']
        rx, ry = C['rx'], C['ry']
        if a == 'l':
            rx = B['x'] + g
        elif a == 'c':
            rx = B['x'] + (B['w'] - C['w']) / 2
        elif a == 'r':
            rx = B['x'] + B['w'] - C['w'] - g
        elif a == 't':
            ry = B['y'] + g
        elif a == 'm':
            ry = B['y'] + (B['h'] - C['h']) / 2
        else:
            ry = B['y'] + B['h'] - C['h'] - g
        cap = self.cur_cap()
        cap.update(pos='xy', dx=js_round(rx) / G['cw'], dy=js_round(ry) / G['cw'])
        self.sync()
        self.update()

    def lay_inout(self, on):
        L = [x for x in self.doc.sel_list() if nmpp(x) and bool(x.lay) != on]
        if not L:
            return
        for x in L:
            x.lay = on
        self.update()
        self.toast((tr('%d장을 레이아웃에 넣음') if on else tr('%d장을 레이아웃에서 뺌')) % len(L))

    # ---------------------------------------------------------------- 미리보기
    def schedule_layout(self, d=150):
        if not self.lay_on:
            return
        if self._lay_job:
            self.root.after_cancel(self._lay_job)
        self._lay_job = self.root.after(d, self.draw_layout_preview)

    def cell_key(self, it, cw):
        g = self.doc.G(it)
        S = self.S
        return repr((it.id, cw, it.cal, it.pos, it.r, it.adj, it.bd, it.shapes, g['crop'], g['bar'], g['label'], g['bg'],
                     S['exp'], S['opt']))

    def cell_image(self, it, cw, ch):
        """칸 미리보기 (skia.Image). 없으면 축소본으로 바로 만들고, 고화질은 백그라운드에서"""
        key = self.cell_key(it, cw)
        c = self.lay_cache.get(it.id)
        if c and c['key'] == key and c['hq']:
            return c['img']
        if not c or c['key'] != key:
            try:
                a, o = pixels.output_preview(it, self.doc, min(CELL_MAX, cw), min(CELL_MAX, ch), hq=False, force_w=cw)
            except Exception:
                log_exc('cell quick')
                return None
            c = {'key': key, 'img': draw.image_from_rgba(a), 'hq': False}
            self.lay_cache[it.id] = c
        if key not in self.lay_pending:
            self.lay_pending.add(key)
            doc2, its = self.snapshot_for([it])
            it2 = its[0]

            def work():
                try:
                    a, o = pixels.output_preview(it2, doc2, min(CELL_MAX, cw), min(CELL_MAX, ch), hq=True, force_w=cw)
                    self.q.put(('layprev', it.id, key, a))
                except Exception:
                    log_exc('cell hq')
            threading.Thread(target=work, daemon=True).start()
        return c['img']

    def on_layprev(self, iid, key, a):
        self.lay_pending.discard(key)
        c = self.lay_cache.get(iid)
        if c is not None and c['key'] != key:
            return
        self.lay_cache[iid] = {'key': key, 'img': draw.image_from_rgba(a), 'hq': True}
        self.schedule_layout(30)

    def lay_list(self):
        L = self.lay_items()
        d = self.lay_drag
        if d and d.get('moved') and 'i' in d and d.get('to') is not None:
            L = list(L)
            L[d['i']], L[d['to']] = L[d['to']], L[d['i']]
        return L

    def draw_layout_preview(self):
        self._lay_job = None
        if not self.lay_on:
            return
        try:
            self._draw_layout()
        except Exception:
            log_exc('layout preview')

    def _draw_layout(self):
        cv = self.lay_cv
        P = self.P
        bw, bh = max(50, cv.winfo_width()), max(50, cv.winfo_height())
        L = self.lay_list()
        doc = self.doc
        G = geom.lay_geom(L, doc) if L else None
        self.lay_count.configure(text=tr('%d장') % len(L) if L else '')
        sel = doc.sel_list()
        cand = [x for x in sel if nmpp(x)]
        n_in = sum(1 for x in cand if x.lay)
        n_out = len(cand) - n_in
        many = len(sel) > 1
        self.lay_sel_lb.configure(text=(tr('%d장 선택') % len(sel) if many else (self.cur().name if self.cur() else '')))
        self.lay_rm.configure(text=(tr('%d장') % n_in if many and n_in else ''))
        self.lay_rm.state(['!disabled'] if n_in else ['disabled'])
        self.lay_add.configure(text=(tr('%d장') % n_out if many and n_out else ''))
        self.lay_add.state(['!disabled'] if n_out else ['disabled'])
        self.lay_save_btn2.state(['!disabled'] if L else ['disabled'])
        surf = draw.surface(bw, bh)
        c = surf.getCanvas()
        c.clear(draw.color(P['stage']))
        if not G:
            self.lay_view = None
            self.lay_out.configure(text=tr('보정된 사진 없음. 사진을 추가하고 1. 보정을 마치면 여기에 나열됨.'), style='OutWarn.TLabel')
            self._show_lay(surf, bw, bh)
            return
        F = self.lay_freeze
        if F:
            s = F['s']
            dx, dy = js_round(F['gx'] - G['ox'] * s), js_round(F['gy'] - G['oy'] * s)
        else:
            s = min((bw - 16) / G['W'], (bh - 16) / G['H'])
            dx, dy = js_round((bw - G['W'] * s) / 2), js_round((bh - G['H'] * s) / 2)
        c.save()
        c.translate(dx, dy)
        c.scale(s, s)
        c.drawRect(skia.Rect.MakeWH(G['W'], G['H']), skia.Paint(Color=draw.color(self.S['lay']['bg'])))
        D0 = self.lay_drag if self.lay_drag and self.lay_drag.get('moved') and 'i' in self.lay_drag else None
        for i, cell in enumerate(G['cells']):
            if D0 and i == D0['to']:
                continue
            im = self.cell_image(cell['it'], cell['w'], cell['h'])
            if im is not None:
                c.drawImageRect(im, skia.Rect.MakeXYWH(cell['x'], cell['y'], cell['w'], cell['h']),
                                skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear))
        draw.draw_lay_labels(c, G, self.S['lay'])
        draw.draw_caps(c, G)
        acc = draw.color('#58c3d3')
        if D0:
            cell = G['cells'][D0['to']]
            c.drawRect(skia.Rect.MakeXYWH(cell['x'], cell['y'], cell['w'], cell['h']),
                       skia.Paint(AntiAlias=True, Color=acc, Style=skia.Paint.kStroke_Style, StrokeWidth=2 / s,
                                  PathEffect=skia.DashPathEffect.Make([10 / s, 6 / s], 0)))
            im = self.cell_image(cell['it'], cell['w'], cell['h'])
            x, y = D0['p'][0] - D0['ox'], D0['p'][1] - D0['oy']
            if im is not None:
                c.drawImageRect(im, skia.Rect.MakeXYWH(x, y, cell['w'], cell['h']), skia.SamplingOptions(skia.FilterMode.kLinear),
                                skia.Paint(Color=skia.Color4f(1, 1, 1, 0.8).toColor()))
            c.drawRect(skia.Rect.MakeXYWH(x, y, cell['w'], cell['h']),
                       skia.Paint(AntiAlias=True, Color=acc, Style=skia.Paint.kStroke_Style, StrokeWidth=3 / s))
        else:
            ids = set(x.id for x in sel)
            for cell in G['cells']:
                if cell['it'].id not in ids:
                    continue
                if many:
                    c.drawRect(skia.Rect.MakeXYWH(cell['x'], cell['y'], cell['w'], cell['h']),
                               skia.Paint(Color=skia.Color4f(88 / 255, 195 / 255, 211 / 255, 0.25).toColor()))
                c.drawRect(skia.Rect.MakeXYWH(cell['x'], cell['y'], cell['w'], cell['h']),
                           skia.Paint(AntiAlias=True, Color=acc, Style=skia.Paint.kStroke_Style,
                                      StrokeWidth=(4 if cell['it'] is self.cur() else 3) / s))
        for C in G['caps']:
            on = C['i'] == doc.cap_sel
            p = skia.Paint(AntiAlias=True, Color=acc if on else skia.Color4f(88 / 255, 195 / 255, 211 / 255, 0.6).toColor(),
                           Style=skia.Paint.kStroke_Style, StrokeWidth=(2 if on else 1.2) / s)
            if not on:
                p.setPathEffect(skia.DashPathEffect.Make([6 / s, 4 / s], 0))
            c.drawRect(skia.Rect.MakeXYWH(C['x'] - 4 / s, C['y'] - 4 / s, C['w'] + 8 / s, C['h'] + 8 / s), p)
        d = self.lay_drag
        if d and d.get('cap') and d.get('gd'):
            p = skia.Paint(AntiAlias=True, Color=draw.color('#ff5ca8'), Style=skia.Paint.kStroke_Style, StrokeWidth=1.2 / s,
                           PathEffect=skia.DashPathEffect.Make([5 / s, 4 / s], 0))
            gd, big = d['gd'], 1e6
            if gd.get('x') is not None:
                c.drawLine(gd['x'] + G['ox'], -big, gd['x'] + G['ox'], big, p)
            if gd.get('y') is not None:
                c.drawLine(-big, gd['y'] + G['oy'], big, gd['y'] + G['oy'], p)
        c.restore()
        self.lay_view = {'G': G, 's': s, 'dx': dx, 'dy': dy}
        ex = [x for x in doc.items if not x.lay]
        nc = sum(1 for x in doc.items if not nmpp(x))
        warns = ['%s: %d × %d px' % (tr('레이아웃 크기'), G['W'], G['H'])]
        big = G['W'] > 30000 or G['H'] > 30000 or G['W'] * G['H'] > 600e6
        if big:
            warns.append(tr('너무 커서 저장이 오래 걸리거나 실패할 수 있음. 6. 내보내기에서 해상도를 낮추는 것을 권장.'))
        if ex:
            warns.append(tr('빠진 사진 %d장') % len(ex) + ': ' + ', '.join(x.name for x in ex))
        if nc:
            warns.append(tr('보정 안 된 %d장은 레이아웃에 들어가지 않음.') % nc)
        self.lay_out.configure(text='\n'.join(warns), style='OutWarn.TLabel' if (big or nc) else 'Out.TLabel')
        self._show_lay(surf, bw, bh)

    def _show_lay(self, surf, bw, bh):
        a = draw.snapshot_rgba(surf, unpremul=False)
        rgb = np.ascontiguousarray(a[:, :, :3])
        self.lay_photo = tk.PhotoImage(data=b'P6\n%d %d\n255\n' % (bw, bh) + rgb.tobytes(), format='ppm')
        self.lay_cv.itemconfigure(self.lay_img_item, image=self.lay_photo)

    # ---------------------------------------------------------------- 마우스
    def lay_pt(self, e):
        V = self.lay_view
        return (e.x - V['dx']) / V['s'], (e.y - V['dy']) / V['s']

    def lay_hit(self, x, y):
        for i, c in enumerate(self.lay_view['G']['cells']):
            if c['x'] <= x <= c['x'] + c['w'] and c['y'] <= y <= c['y'] + c['h']:
                return i
        return -1

    def lay_slot(self, x, y):
        G = self.lay_view['G']
        c = clamp(math.floor((x - G['ox'] + G['gx'] / 2) / (G['cw'] + G['gx'])), 0, G['cols'] - 1)
        r = clamp(math.floor((y - G['oy'] + G['gy'] / 2) / (G['ch'] + G['gy'])), 0, G['rows'] - 1)
        return int(clamp(r * G['cols'] + c, 0, len(G['cells']) - 1))

    def lay_cap_hit(self, x, y):
        t = 6 / self.lay_view['s']
        for C in reversed(self.lay_view['G']['caps']):
            if C['x'] - t <= x <= C['x'] + C['w'] + t and C['y'] - t <= y <= C['y'] + C['h'] + t:
                return C
        return None

    def lay_hover(self, e):
        if not self.lay_view or self.lay_drag:
            return
        x, y = self.lay_pt(e)
        self.lay_cv.configure(cursor='fleur' if self.lay_cap_hit(x, y) else ('hand2' if self.lay_hit(x, y) >= 0 else ''))

    def lay_press(self, e):
        self.del_ctx = 'lay'
        self.lay_cv.focus_set()
        if not self.lay_view:
            return
        x, y = self.lay_pt(e)
        C = self.lay_cap_hit(x, y)
        V = self.lay_view
        G = V['G']
        if C:
            self.doc.cap_sel = C['i']
            self.sync()
            boxes = [{'x': 0, 'y': 0, 'w': G['gW'], 'h': G['gH']}] + [{'x': c['x'] - G['ox'], 'y': c['y'] - G['oy'], 'w': c['w'], 'h': c['h']} for c in G['cells']]
            self.lay_drag = {'cap': True, 'ci': C['i'], 'x0': e.x, 'y0': e.y, 'moved': False, 'ox': x - C['x'], 'oy': y - C['y'],
                             'F': {'s': V['s'], 'gx': V['dx'] + G['ox'] * V['s'], 'gy': V['dy'] + G['oy'] * V['s']},
                             'w': C['w'], 'h': C['h'], 'cw': G['cw'], 'gap': C['gap'], 'boxes': boxes, 'gd': None}
            self.draw_layout_preview()
            return
        i = self.lay_hit(x, y)
        if i < 0:
            if not (e.state & 0x5):
                self.clear_sel()
            return
        c = G['cells'][i]
        if e.state & 0x5:
            self.lay_drag = {'pick': True, 'it': c['it'], 'ctrl': bool(e.state & 0x4), 'shift': bool(e.state & 0x1)}
            return
        self.lay_drag = {'i': i, 'to': i, 'x0': e.x, 'y0': e.y, 'moved': False, 'p': (x, y), 'ox': x - c['x'], 'oy': y - c['y'], 'it': c['it']}

    def lay_motion(self, e):
        d = self.lay_drag
        if not d or d.get('pick') or not self.lay_view:
            return
        if not d['moved'] and math.hypot(e.x - d['x0'], e.y - d['y0']) < (3 if d.get('cap') else 5):
            return
        if d.get('cap'):
            d['moved'] = True
            F = d['F']
            rx = (e.x - F['gx']) / F['s'] - d['ox']
            ry = (e.y - F['gy']) / F['s'] - d['oy']
            bw, bh = self.lay_cv.winfo_width(), self.lay_cv.winfo_height()
            rx = clamp(rx, -F['gx'] / F['s'], (bw - F['gx']) / F['s'] - d['w'])
            ry = clamp(ry, -F['gy'] / F['s'], (bh - F['gy']) / F['s'] - d['h'])
            d['gd'] = None
            if not (e.state & 0x20008):          # Alt: 자동 맞춤 끄기
                rx, ry, d['gd'] = self.cap_snap(d, rx, ry)
            caps = self.S['lay']['caps']
            if 0 <= d['ci'] < len(caps):
                caps[d['ci']].update(pos='xy', dx=rx / d['cw'], dy=ry / d['cw'])
            self.sync()
            self.lay_freeze = F
            self.draw_layout_preview()
            self.lay_freeze = None
            return
        d['moved'] = True
        self.lay_cv.configure(cursor='fleur')
        x, y = self.lay_pt(e)
        d['p'] = (x, y)
        d['to'] = self.lay_slot(x, y)
        keep = self.lay_view
        self.draw_layout_preview()
        self.lay_view = keep

    def cap_snap(self, d, rx, ry):
        t = 8 / d['F']['s']
        w, h, g = d['w'], d['h'], d['gap']
        bx = by = None
        ex = ey = t
        for B in d['boxes']:
            for v, o in ((B['x'], 0), (B['x'] + B['w'] / 2, w / 2), (B['x'] + B['w'], w), (B['x'] + g, 0),
                         (B['x'] + B['w'] - g, w), (B['x'] + B['w'] + g, 0), (B['x'] - g, w)):
                er = abs(rx + o - v)
                if er < ex:
                    ex, bx = er, (v, o)
            for v, o in ((B['y'], 0), (B['y'] + B['h'] / 2, h / 2), (B['y'] + B['h'], h), (B['y'] + g, 0),
                         (B['y'] + B['h'] - g, h), (B['y'] + B['h'] + g, 0), (B['y'] - g, h)):
                er = abs(ry + o - v)
                if er < ey:
                    ey, by = er, (v, o)
        return (bx[0] - bx[1] if bx else rx), (by[0] - by[1] if by else ry), {'x': bx[0] if bx else None, 'y': by[0] if by else None}

    def lay_release(self, e):
        d, self.lay_drag = self.lay_drag, None
        if not d:
            return
        self.lay_cv.configure(cursor='')
        if d.get('pick'):
            L = self.lay_items()
            it = d['it']
            if it in self.doc.items:
                self.pick_sel(self.doc.items.index(it), d['ctrl'], d['shift'], order=L)
            return
        if d.get('cap'):
            if d['moved']:
                self.update()
            else:
                self.draw_layout_preview()
            return
        if not d['moved']:
            it = d['it']
            if it in self.doc.items:
                self.select(self.doc.items.index(it))
            return
        if d['to'] != d['i']:
            L = self.lay_items()
            L[d['i']], L[d['to']] = L[d['to']], L[d['i']]
            items = self.doc.items
            slots = [k for k, x in enumerate(items) if nmpp(x) and x.lay]
            c0 = self.cur()
            for n, k in enumerate(slots):
                items[k] = L[n]
            self.doc.ci = items.index(c0) if c0 in items else 0
            self.list.redraw()
            self.sync()
            self.commit()
        self.update()
        self.draw_layout_preview()

    # ---------------------------------------------------------------- 저장
    def save_layout(self):
        L = self.lay_items()
        if not L:
            return self.toast(tr('보정된 사진 없음'))
        if self.saving:
            return self.toast(tr('저장 중…'))
        G = geom.lay_geom(L, self.doc)
        if G['W'] * G['H'] > 2e9:
            messagebox.showwarning(tr('레이아웃 저장'), tr('레이아웃이 너무 큼') + ' (%d × %d px). ' % (G['W'], G['H']) +
                                   tr('6. 내보내기에서 해상도를 낮춰야 함.'), parent=self.root)
            return
        d = self.ensure_out_dir()
        if not d:
            return self.toast(tr('저장 폴더를 선택하지 않음'))
        doc2, its = self.snapshot_for(L)
        G2 = geom.lay_geom(its, doc2)
        ext = {'png': 'png', 'tiff': 'tif', 'jpeg': 'jpg'}[doc2.S['exp']['fmt']]
        path = unique_path(d, 'layout_%s.%s' % (time.strftime('%Y%m%d_%H%M%S'), ext))
        self.saving = True

        def work():
            done, fail = [], []
            try:
                self.q.put(('prog', 0, tr('레이아웃 저장 중') + ': ' + os.path.basename(path)))
                img = pixels.compose_layout(doc2, G2)
                pixels.save_image(img, path, doc2.S['exp'], None, None, progress=lambda pc: self.q.put(('prog', pc, None)))
                done.append((its[0], path, None))
            except Exception as ex:
                log_exc('save layout')
                fail.append((its[0], str(ex)))
            self.q.put(('saved', done, fail, d))
        threading.Thread(target=work, daemon=True).start()
