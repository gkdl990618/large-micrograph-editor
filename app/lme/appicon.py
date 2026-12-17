"""프로그램 아이콘 (Skia로 그림)"""
import base64
import tkinter as tk

import skia


def render(size=256):
    surf = skia.Surface(size, size)
    c = surf.getCanvas()
    c.clear(skia.ColorTRANSPARENT)
    s = size / 256.0
    c.scale(s, s)
    c.drawRoundRect(skia.Rect.MakeXYWH(12, 12, 232, 232), 48, 48, skia.Paint(AntiAlias=True, Color=skia.Color(11, 111, 126)))
    p = skia.Paint(AntiAlias=True, Color=skia.Color(207, 239, 244), Style=skia.Paint.kStroke_Style, StrokeWidth=16)
    c.drawCircle(108, 104, 50, p)
    p.setStrokeCap(skia.Paint.kRound_Cap)
    c.drawLine(146, 142, 184, 180, p)
    w = skia.Paint(AntiAlias=True, Color=skia.ColorWHITE)
    c.drawRect(skia.Rect.MakeXYWH(52, 196, 104, 14), w)
    c.drawRect(skia.Rect.MakeXYWH(52, 186, 8, 34), w)
    c.drawRect(skia.Rect.MakeXYWH(148, 186, 8, 34), w)
    return surf.makeImageSnapshot()


def png_bytes(size=256):
    return bytes(render(size).encodeToData())


def set_icon(root):
    imgs = [tk.PhotoImage(data=base64.b64encode(png_bytes(n)).decode('ascii')) for n in (16, 32, 48, 256)]
    root.iconphoto(True, *imgs)
    root._icons = imgs


def write_ico(path):
    """Windows 아이콘(.ico): PNG 여러 크기를 묶음"""
    import struct
    sizes = (16, 24, 32, 48, 64, 128, 256)
    pngs = [png_bytes(n) for n in sizes]
    head = struct.pack('<HHH', 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    ent = b''
    for n, d in zip(sizes, pngs):
        ent += struct.pack('<BBBBHHII', n % 256, n % 256, 0, 0, 1, 32, len(d), off)
        off += len(d)
    with open(path, 'wb') as f:
        f.write(head + ent + b''.join(pngs))
