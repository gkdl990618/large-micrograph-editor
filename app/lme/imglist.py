"""왼쪽 이미지 목록 (썸네일·이름·상태·메모, 여러 장 선택, 끌어서 순서 바꾸기)"""
import tkinter as tk

from .i18n import tr

ROW = 62
TH = 50


class ImageList(tk.Frame):
    def __init__(self, master, app, P):
        super().__init__(master, background=P['panel'], highlightthickness=0, bd=0)
        self.app, self.P = app, P
        self.cv = tk.Canvas(self, background=P['panel'], highlightthickness=0, bd=0, takefocus=1)
        self.sb = tk.Scrollbar(self, orient='vertical', command=self.cv.yview, width=10)
        self.cv.configure(yscrollcommand=self.sb.set)
        self.cv.pack(side='left', fill='both', expand=True)
        self.sb.pack(side='right', fill='y')
        self.thumbs = {}
        self.rows = []          # [(y0, y1, index)]
        self.drag = None
        self.hover = -1
        self.cv.bind('<Configure>', lambda e: self.redraw())
        self.cv.bind('<ButtonPress-1>', self.on_press)
        self.cv.bind('<B1-Motion>', self.on_motion)
        self.cv.bind('<ButtonRelease-1>', self.on_release)
        self.cv.bind('<Double-Button-1>', self.on_double)
        self.cv.bind('<Button-3>', self.on_menu)
        self.cv.bind('<Motion>', self.on_hover)
        self.cv.bind('<Leave>', lambda e: self.set_hover(-1))
        self.cv.bind('<MouseWheel>', lambda e: self.cv.yview_scroll(-1 if e.delta > 0 else 1, 'units'))
        self.cv.bind('<Button-4>', lambda e: self.cv.yview_scroll(-1, 'units'))
        self.cv.bind('<Button-5>', lambda e: self.cv.yview_scroll(1, 'units'))

    def thumb(self, it):
        ph = self.thumbs.get(it.id)
        if ph is None:
            try:
                t = it.src.thumb(TH)
                data = b'P6\n%d %d\n255\n' % (t.width, t.height) + t.write_to_memory()
                ph = tk.PhotoImage(data=data, format='ppm')
            except Exception:
                ph = None
            self.thumbs[it.id] = ph
        return ph

    def row_h(self, it):
        return ROW + (16 if it.memo else 0)

    def redraw(self):
        cv, P, app = self.cv, self.P, self.app
        cv.delete('all')
        doc = app.doc
        items = doc.items
        W = max(120, cv.winfo_width())
        self.rows = []
        if not items:
            cv.create_text(W // 2, 40, width=W - 24, justify='center', fill=P['mute'], font=P['font'],
                           text=tr(app.empty_list_text()))
            cv.configure(scrollregion=(0, 0, W, 80))
            return
        sel = set(x.id for x in doc.sel_list()) if len(doc.sel_list()) > 1 else set()
        y = 2
        for i, it in enumerate(items):
            h = self.row_h(it)
            cur = i == doc.ci
            bg = P['accsoft'] if cur else (P['soft'] if it.id in sel else (P['soft'] if i == self.hover else P['panel']))
            cv.create_rectangle(2, y, W - 2, y + h - 2, fill=bg, outline=P['acc'] if it.id in sel else bg, width=1)
            if cur:
                cv.create_rectangle(2, y, 5, y + h - 2, fill=P['acc'], outline=P['acc'])
            ph = self.thumb(it)
            if ph:
                cv.create_image(10 + TH // 2, y + (h - 2) // 2 if not it.memo else y + 6 + TH // 2, image=ph)
            x = 18 + TH
            st, stt = app.status_of(it)
            cv.create_text(x, y + 8, anchor='nw', text=it.name, fill=P['ink'], font=P['fontb'], width=W - x - 26)
            cv.create_text(x, y + 26, anchor='nw', text=tr(stt), fill=P['warn'] if st == 'need' else P['ok'],
                           font=P['fonts'])
            cv.create_text(x, y + 41, anchor='nw', text=tr(app.meta_of(it)), fill=P['mute'], font=P['fonts'],
                           width=W - x - 8)
            if it.memo:
                cv.create_text(x, y + 56, anchor='nw', text=it.memo.split('\n')[0][:60], fill=P['mute'],
                               font=P['fonts'], width=W - x - 8)
            if i == self.hover:
                cv.create_text(W - 14, y + 12, text='✕', fill=P['mute'], font=P['font'], tags=('rm',))
            self.rows.append((y, y + h, i))
            y += h
        if self.drag and self.drag.get('moved'):
            to = self.drag['to']
            yy = self.rows[to][0] if to < len(self.rows) else self.rows[-1][1]
            cv.create_line(4, yy, W - 4, yy, fill=P['acc'], width=3)
        cv.configure(scrollregion=(0, 0, W, y + 4))

    def index_at(self, y):
        y = self.cv.canvasy(y)
        for y0, y1, i in self.rows:
            if y0 <= y < y1:
                return i
        return -1

    def slot_at(self, y):
        y = self.cv.canvasy(y)
        for y0, y1, i in self.rows:
            if y < (y0 + y1) / 2:
                return i
        return len(self.rows)

    def set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.redraw()

    def on_hover(self, e):
        if not self.drag:
            self.set_hover(self.index_at(e.y))

    def on_press(self, e):
        self.cv.focus_set()
        self.app.del_ctx = 'list'
        i = self.index_at(e.y)
        if i < 0:
            return
        W = self.cv.winfo_width()
        y = self.cv.canvasy(e.y)
        y0 = next(r[0] for r in self.rows if r[2] == i)
        if e.x > W - 26 and y - y0 < 24:
            self.app.remove_images([self.app.doc.items[i]])
            return
        self.drag = {'i': i, 'y0': e.y, 'moved': False, 'to': i, 'state': e.state}

    def on_motion(self, e):
        d = self.drag
        if not d:
            return
        if not d['moved'] and abs(e.y - d['y0']) < 6:
            return
        d['moved'] = True
        d['to'] = self.slot_at(e.y)
        h = self.cv.winfo_height()
        if e.y < 10:
            self.cv.yview_scroll(-1, 'units')
        elif e.y > h - 10:
            self.cv.yview_scroll(1, 'units')
        self.redraw()

    def on_release(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        if d['moved']:
            to = d['to']
            if to > d['i']:
                to -= 1
            if to != d['i']:
                self.app.reorder(d['i'], to)
            else:
                self.redraw()
            return
        self.app.pick_sel(d['i'], ctrl=bool(d['state'] & 0x4), shift=bool(d['state'] & 0x1))

    def on_double(self, e):
        i = self.index_at(e.y)
        if i >= 0:
            self.app.open_memo(self.app.doc.items[i], e.x_root, e.y_root, focus_name=True)

    def on_menu(self, e):
        i = self.index_at(e.y)
        if i >= 0:
            self.app.open_memo(self.app.doc.items[i], e.x_root, e.y_root)

    def see(self, i):
        for y0, y1, k in self.rows:
            if k == i:
                total = self.rows[-1][1] if self.rows else 1
                top, bot = self.cv.canvasy(0), self.cv.canvasy(self.cv.winfo_height())
                if y0 < top:
                    self.cv.yview_moveto(y0 / total)
                elif y1 > bot:
                    self.cv.yview_moveto(max(0, (y1 - self.cv.winfo_height())) / total)
                return
