"""작은 화면 부품: 스크롤 영역, 단추 묶음(세그먼트), 색 단추, 그림 고르기 메뉴"""
import tkinter as tk
from tkinter import ttk, colorchooser

from .i18n import tr


class ScrollFrame(ttk.Frame):
    """세로 스크롤되는 영역 (inner에 내용을 넣음)"""

    def __init__(self, master, P, **kw):
        super().__init__(master, **kw)
        self.cv = tk.Canvas(self, background=P['panel'], highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient='vertical', command=self.cv.yview)
        self.inner = ttk.Frame(self.cv, padding=(12, 8, 12, 12))
        self.win = self.cv.create_window(0, 0, anchor='nw', window=self.inner)
        self.cv.configure(yscrollcommand=self.sb.set)
        self.cv.pack(side='left', fill='both', expand=True)
        self.sb.pack(side='right', fill='y')
        self.inner.bind('<Configure>', lambda e: self.cv.configure(scrollregion=self.cv.bbox('all')))
        self.cv.bind('<Configure>', lambda e: self.cv.itemconfigure(self.win, width=e.width))
        for w in (self.cv, self.inner):
            w.bind('<Enter>', self._bind_wheel)
            w.bind('<Leave>', self._unbind_wheel)

    def _bind_wheel(self, e):
        self.cv.bind_all('<MouseWheel>', self._wheel)
        self.cv.bind_all('<Button-4>', lambda e: self.cv.yview_scroll(-2, 'units'))
        self.cv.bind_all('<Button-5>', lambda e: self.cv.yview_scroll(2, 'units'))

    def _unbind_wheel(self, e):
        self.cv.unbind_all('<MouseWheel>')
        self.cv.unbind_all('<Button-4>')
        self.cv.unbind_all('<Button-5>')

    def _wheel(self, e):
        w = e.widget
        try:
            if isinstance(w, (ttk.Combobox, tk.Listbox)) or str(w).endswith('.!scale'):
                return
        except Exception:
            pass
        if self.inner.winfo_height() > self.cv.winfo_height():
            self.cv.yview_scroll(-1 if e.delta > 0 else 1, 'units')


class Seg(ttk.Frame):
    """세그먼트 단추 (하나만 눌린 상태). opts: [(값, 글씨, 아이콘)]"""

    def __init__(self, master, opts, command, style='Seg.TButton', on_style='On.TButton', width=None):
        super().__init__(master)
        self.btns = {}
        self.command = command
        self.style, self.on_style = style, on_style
        for v, txt, ico in opts:
            kw = {}
            if ico is not None:
                kw['image'] = ico
                kw['compound'] = 'left' if txt else 'image'
            b = ttk.Button(self, text=tr(txt) if txt else '', style=style, command=lambda v=v: self.command(v),
                           width=width, **kw)
            b.pack(side='left', padx=(0, 2))
            self.btns[v] = b
        self.value = None

    def set(self, v):
        self.value = v
        for k, b in self.btns.items():
            b.configure(style=self.on_style if k == v else self.style)

    def state(self, st):
        for b in self.btns.values():
            b.state(st)


class ColorButton(tk.Label):
    """색 견본을 누르면 색 고르기 창"""

    def __init__(self, master, P, command, width=4):
        super().__init__(master, width=width, relief='solid', bd=1, background='#ffffff', cursor='hand2')
        self.command = command
        self.value = '#ffffff'
        self.bind('<Button-1>', self.pick)

    def set(self, v):
        self.value = v or '#000000'
        try:
            self.configure(background=self.value)
        except tk.TclError:
            pass

    def pick(self, e=None):
        r = colorchooser.askcolor(color=self.value, parent=self)
        if r and r[1]:
            self.set(r[1])
            self.command(r[1])


class PickMenu(ttk.Menubutton):
    """그림으로 고르는 메뉴 (선 모양·화살표 머리 등). opts: [(값, 글씨, PhotoImage)]"""

    def __init__(self, master, opts, command, cols=3):
        super().__init__(master, direction='below')
        self.opts = opts
        self.command = command
        self.menu = tk.Menu(self, tearoff=0)
        for i, (v, t, img) in enumerate(opts):
            self.menu.add_command(image=img, label=tr(t), compound='left', command=lambda v=v: self._pick(v),
                                  columnbreak=1 if cols and i and i % cols == 0 else 0)
        self['menu'] = self.menu
        self.value = None

    def _pick(self, v):
        self.set(v)
        self.command(v)

    def set(self, v):
        self.value = v
        o = next((o for o in self.opts if o[0] == v), self.opts[0])
        self.configure(image=o[2], text='', compound='image')


def row(parent, label, r, padx=(0, 8)):
    """설정 한 줄: 왼쪽 이름 + 오른쪽 내용 프레임"""
    if label is not None:
        ttk.Label(parent, text=tr(label)).grid(row=r, column=0, sticky='w', pady=3, padx=padx)
    f = ttk.Frame(parent)
    f.grid(row=r, column=1, sticky='ew', pady=3)
    return f


def note(parent, text, r=None, warn=False, wrap=300, **grid):
    lb = ttk.Label(parent, text=tr(text), style='Warn.TLabel' if warn else 'Small.TLabel', wraplength=wrap,
                   justify='left')
    if r is not None:
        lb.grid(row=r, column=0, columnspan=2, sticky='w', pady=(2, 6), **grid)
    return lb
