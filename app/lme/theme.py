"""화면 색·글꼴·아이콘 (현미경 사진 편집기와 같은 색 구성)"""
import base64
import sys
import tkinter as tk
from tkinter import ttk, font as tkfont

import skia

_CHK = {'n': 0}

PAL = {
    'light': dict(bg='#eef0f2', panel='#ffffff', ink='#14181c', mute='#5b646d', line='#dde2e6', soft='#f4f6f7',
                  acc='#0b6f7e', accink='#ffffff', accsoft='#dff2f4', warn='#a3470b', warnsoft='#fdebdc',
                  stage='#dfe3e6', stbar='#f4f6f7', stline='#d3d8dc', stbtn='#ffffff', stink='#2b3137',
                  stmute='#5b646d', sel='#cfe9ed', ok='#1f7a3a'),
    'dark': dict(bg='#121416', panel='#1b1e21', ink='#e7eaed', mute='#9aa3ac', line='#2d3237', soft='#23272b',
                 acc='#58c3d3', accink='#05272d', accsoft='#123a40', warn='#f0a061', warnsoft='#3d2614',
                 stage='#1d2023', stbar='#16191b', stline='#2b2f33', stbtn='#202427', stink='#cdd3d8',
                 stmute='#aeb6bd', sel='#1f4a52', ok='#6fd08c'),
}

ICO = {
    'gear': '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    'fit': '<rect x="8.5" y="8.5" width="7" height="7" rx="1"/><path d="M3 8V3h5M3 3l4.5 4.5M21 8V3h-5M21 3l-4.5 4.5M3 16v5h5M3 21l4.5-4.5M21 16v5h-5M21 21l-4.5-4.5"/>',
    'undo': '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    'redo': '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
    'prev': '<path class="f" d="M16 5v14L6 12z"/>', 'next': '<path class="f" d="M8 5v14l10-7z"/>',
    'x': '<path d="M6 6l12 12M18 6 6 18"/>', 'plus': '<path d="M12 5v14M5 12h14"/>', 'minus': '<path d="M5 12h14"/>',
    'trash': '<path d="M3 6h18M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    'rotl': '<path d="M2.5 4v6h6"/><path d="M4.5 15a8 8 0 1 0 1.9-8.3L2.5 10"/>',
    'rotr': '<path d="M21.5 4v6h-6"/><path d="M19.5 15a8 8 0 1 1-1.9-8.3l3.9 3.3"/>',
    'zero': '<path d="M3 15h18"/><path d="M8 15a4 4 0 0 1 8 0" stroke-dasharray="2 2.5"/>',
    'center': '<circle cx="12" cy="12" r="7"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/><circle class="f" cx="12" cy="12" r="1.6"/>',
    'ctl': '<path d="M17 17 7 7M7 15V7h8"/>', 'ctr': '<path d="M7 17 17 7M9 7h8v8"/>',
    'cbl': '<path d="M17 7 7 17M7 9v8h8"/>', 'cbr': '<path d="m7 7 10 10M17 9v8H9"/>',
    'up': '<path d="M12 19V5M5 12l7-7 7 7"/>', 'down': '<path d="M12 5v14M19 12l-7 7-7-7"/>',
    'left': '<path d="M19 12H5M12 19l-7-7 7-7"/>', 'right': '<path d="M5 12h14M12 5l7 7-7 7"/>',
    'al': '<path d="M4 3v18"/><rect x="7.5" y="6" width="12.5" height="4" rx="1"/><rect x="7.5" y="14" width="7.5" height="4" rx="1"/>',
    'ac': '<path d="M12 3v18"/><rect x="5" y="6" width="14" height="4" rx="1"/><rect x="8" y="14" width="8" height="4" rx="1"/>',
    'ar': '<path d="M20 3v18"/><rect x="4" y="6" width="12.5" height="4" rx="1"/><rect x="9" y="14" width="7.5" height="4" rx="1"/>',
    'at': '<path d="M3 4h18"/><rect x="6" y="7.5" width="4" height="12.5" rx="1"/><rect x="14" y="7.5" width="4" height="7.5" rx="1"/>',
    'am': '<path d="M3 12h18"/><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="8" width="4" height="8" rx="1"/>',
    'ab': '<path d="M3 20h18"/><rect x="6" y="4" width="4" height="12.5" rx="1"/><rect x="14" y="9" width="4" height="7.5" rx="1"/>',
    'cursor': '<path d="M6 3v15l4-4 2.8 6.2 2.6-1.2-2.8-6.1H18z"/>', 'arrow': '<path d="M5 19 19 5M10 5h9v9"/>',
    'rect': '<rect x="4" y="6" width="16" height="12" rx="1"/>', 'ellipse': '<ellipse cx="12" cy="12" rx="9" ry="6.5"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    'half': '<circle cx="12" cy="12" r="9"/><path class="f" d="M12 3a9 9 0 0 0 0 18z"/>',
    'info': '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
    'car': '<path d="m6 9 6 6 6-6"/>',
    'folder': '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    'play': '<path class="f" d="M8 5v14l11-7z"/>',
    'one': '<path d="M4 7h3v10M4 17h6M14 9.5v.01M14 14.5v.01M17 7h3v10M17 17h3"/>',
    'map': '<rect x="3" y="5" width="18" height="14" rx="1.5"/><rect class="f" x="11" y="9" width="7" height="6" rx="1"/>',
}


def system_dark():
    """Windows 화면 모드 (앱 다크 모드면 True)"""
    if sys.platform.startswith('win'):
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize')
            v, _ = winreg.QueryValueEx(k, 'AppsUseLightTheme')
            return v == 0
        except Exception:
            return False
    return False


def resolve(mode):
    if mode == 'auto':
        return 'dark' if system_dark() else 'light'
    return mode if mode in PAL else 'light'


def ui_font_family(root):
    fams = set(tkfont.families(root))
    for f in ('Malgun Gothic', '맑은 고딕', 'Segoe UI', 'Noto Sans CJK KR', 'NanumGothic', 'DejaVu Sans'):
        if f in fams:
            return f
    return 'TkDefaultFont'


def apply(root, mode):
    """ttk 모양을 화면 모드에 맞춤. 반환: 색 사전"""
    P = dict(PAL[resolve(mode)])
    fam = ui_font_family(root)
    P['font'] = (fam, 9)
    P['fontb'] = (fam, 9, 'bold')
    P['fonts'] = (fam, 8)
    P['fontl'] = (fam, 11, 'bold')
    P['family'] = fam
    for nm in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
        try:
            tkfont.nametofont(nm).configure(family=fam, size=9)
        except Exception:
            pass
    st = ttk.Style(root)
    st.theme_use('clam')
    bg, panel, ink, mute, line, soft, acc = P['bg'], P['panel'], P['ink'], P['mute'], P['line'], P['soft'], P['acc']
    st.configure('.', background=panel, foreground=ink, fieldbackground=soft, bordercolor=line, lightcolor=panel,
                 darkcolor=panel, troughcolor=soft, selectbackground=acc, selectforeground=P['accink'],
                 insertcolor=ink, arrowcolor=mute, focuscolor=acc, font=P['font'])
    st.map('.', foreground=[('disabled', mute)])
    st.configure('TFrame', background=panel)
    st.configure('Bg.TFrame', background=bg)
    st.configure('Soft.TFrame', background=soft)
    st.configure('Stage.TFrame', background=P['stbar'])
    st.configure('TLabel', background=panel, foreground=ink)
    st.configure('Mute.TLabel', foreground=mute)
    st.configure('Small.TLabel', foreground=mute, font=P['fonts'])
    st.configure('Warn.TLabel', foreground=P['warn'])
    st.configure('Title.TLabel', font=P['fontl'], background=panel)
    st.configure('H.TLabel', font=P['fontb'])
    st.configure('Out.TLabel', background=soft, foreground=ink, padding=(8, 6))
    st.configure('OutWarn.TLabel', background=P['warnsoft'], foreground=P['warn'], padding=(8, 6))
    st.configure('Stage.TLabel', background=P['stbar'], foreground=P['stmute'])
    st.configure('TButton', background=soft, foreground=ink, bordercolor=line, lightcolor=soft, darkcolor=soft,
                 padding=(8, 3), relief='flat', width=0)
    st.map('TButton', background=[('pressed', P['accsoft']), ('active', P['accsoft']), ('disabled', panel)],
           bordercolor=[('focus', acc), ('active', acc)])
    st.configure('Pri.TButton', background=acc, foreground=P['accink'], lightcolor=acc, darkcolor=acc, bordercolor=acc)
    st.map('Pri.TButton', background=[('active', acc), ('disabled', soft)], foreground=[('disabled', mute)])
    st.configure('Ico.TButton', padding=(3, 2), width=0)
    st.configure('Seg.TButton', padding=(7, 3), width=0)
    st.configure('On.TButton', background=P['accsoft'], foreground=acc, bordercolor=acc, lightcolor=P['accsoft'],
                 darkcolor=P['accsoft'], padding=(7, 3))
    st.map('On.TButton', background=[('active', P['accsoft'])])
    st.configure('OnIco.TButton', background=P['accsoft'], bordercolor=acc, lightcolor=P['accsoft'],
                 darkcolor=P['accsoft'], padding=(3, 2))
    st.configure('Stage.TButton', background=P['stbtn'], foreground=P['stink'], bordercolor=P['stline'],
                 lightcolor=P['stbtn'], darkcolor=P['stbtn'], padding=(6, 2))
    st.map('Stage.TButton', background=[('active', P['accsoft'])])
    st.configure('StageOn.TButton', background=P['accsoft'], foreground=acc, bordercolor=acc,
                 lightcolor=P['accsoft'], darkcolor=P['accsoft'], padding=(6, 2))
    st.configure('TCheckbutton', background=panel, foreground=ink)
    st.map('TCheckbutton', background=[('active', panel)])
    try:
        _CHK['n'] += 1
        name = 'Lme%d.Checkbutton.indicator' % _CHK['n']
        P['_chk'] = (_check_img(False, P), _check_img(True, P), _check_img(False, P, dis=True))
        st.element_create(name, 'image', P['_chk'][0], ('disabled', P['_chk'][2]), ('selected', P['_chk'][1]),
                          border=0, sticky='w')
        st.layout('TCheckbutton', [('Checkbutton.padding', {'sticky': 'nswe', 'children': [
            (name, {'side': 'left', 'sticky': ''}),
            ('Checkbutton.label', {'side': 'left', 'sticky': 'nswe', 'expand': 1})]})])
        st.configure('TCheckbutton', padding=(0, 2))
        root._chk_imgs = P['_chk']
    except tk.TclError:
        pass
    st.configure('TRadiobutton', background=panel, foreground=ink)
    st.configure('TEntry', fieldbackground=soft, foreground=ink, bordercolor=line, lightcolor=soft, darkcolor=soft,
                 padding=(4, 2))
    st.map('TEntry', bordercolor=[('focus', acc)], fieldbackground=[('readonly', panel), ('disabled', panel)])
    st.configure('TCombobox', fieldbackground=soft, foreground=ink, background=soft, bordercolor=line,
                 arrowcolor=mute, padding=(4, 2))
    st.map('TCombobox', fieldbackground=[('readonly', soft)], foreground=[('readonly', ink)],
           selectbackground=[('readonly', soft)], selectforeground=[('readonly', ink)], bordercolor=[('focus', acc)])
    root.option_add('*TCombobox*Listbox.background', soft)
    root.option_add('*TCombobox*Listbox.foreground', ink)
    root.option_add('*TCombobox*Listbox.selectBackground', acc)
    root.option_add('*TCombobox*Listbox.selectForeground', P['accink'])
    st.configure('Horizontal.TScale', background=panel, troughcolor=soft, bordercolor=line, lightcolor=acc, darkcolor=acc)
    st.configure('TNotebook', background=panel, bordercolor=line, tabmargins=(4, 4, 4, 0))
    st.configure('TNotebook.Tab', background=soft, foreground=mute, bordercolor=line, lightcolor=soft, padding=(5, 4))
    st.map('TNotebook.Tab', background=[('selected', panel)], foreground=[('selected', acc)],
           lightcolor=[('selected', panel)])
    st.configure('TScrollbar', background=soft, troughcolor=panel, bordercolor=panel, arrowcolor=mute,
                 lightcolor=soft, darkcolor=soft)
    st.configure('TSeparator', background=line)
    st.configure('TProgressbar', background=acc, troughcolor=soft, bordercolor=line, lightcolor=acc, darkcolor=acc)
    st.configure('TMenubutton', background=soft, foreground=ink, bordercolor=line, arrowcolor=mute, padding=(4, 2))
    st.configure('TSpinbox', fieldbackground=soft, foreground=ink, bordercolor=line, arrowcolor=mute)
    root.configure(background=bg)
    return P


def icon(name, color, size=18, stroke=2.0):
    """아이콘 PhotoImage (Skia로 SVG를 그림)"""
    body = ICO.get(name, '')
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 24 24" fill="none" stroke="%s" '
           'stroke-width="%g" stroke-linecap="round" stroke-linejoin="round">' % (size, size, color, stroke)
           + body.replace('class="f"', 'style="fill:%s;stroke:none"' % color) + '</svg>')
    dom = skia.SVGDOM.MakeFromStream(skia.MemoryStream(svg.encode('utf-8')))
    surf = skia.Surface(size, size)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    dom.setContainerSize(skia.Size(size, size))
    dom.render(c)
    data = bytes(surf.makeImageSnapshot().encodeToData())
    return tk.PhotoImage(data=base64.b64encode(data).decode('ascii'))


def png_photo(rgba):
    """numpy RGBA → PhotoImage (투명 포함)"""
    from .draw import image_from_rgba
    im = image_from_rgba(rgba)
    return tk.PhotoImage(data=base64.b64encode(bytes(im.encodeToData())).decode('ascii'))


def _check_img(on, P, dis=False):
    """체크 상자 그림 (16 px)"""
    n = 16
    surf = skia.Surface(n, n)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    from .draw import color
    r = skia.Rect.MakeXYWH(1.5, 1.5, n - 3, n - 3)
    if on:
        c.drawRoundRect(r, 3, 3, skia.Paint(AntiAlias=True, Color=color(P['mute'] if dis else P['acc'])))
        p = skia.Paint(AntiAlias=True, Color=color(P['accink'] if not dis else P['panel']), Style=skia.Paint.kStroke_Style,
                       StrokeWidth=2, StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)
        path = skia.Path()
        path.moveTo(4.5, 8.3)
        path.lineTo(7, 10.8)
        path.lineTo(11.6, 5.4)
        c.drawPath(path, p)
    else:
        c.drawRoundRect(r, 3, 3, skia.Paint(AntiAlias=True, Color=color(P['soft'])))
        c.drawRoundRect(r, 3, 3, skia.Paint(AntiAlias=True, Color=color(P['line'] if dis else P['mute']),
                                            Style=skia.Paint.kStroke_Style, StrokeWidth=1.2))
    data = bytes(surf.makeImageSnapshot().encodeToData())
    return tk.PhotoImage(data=base64.b64encode(data).decode('ascii'))
