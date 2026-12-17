"""편집 상태 (현미경 사진 편집기와 같은 구조)
- 설정 S: opt, crop, bar, label, bg, exp, shp, lay
- 그룹: 자르기 크기와 스케일바 설정(crop·bar·label·bg)을 그룹 단위로 공유
- 사진(Item): 보정값, 자르기 위치·회전, 밝기·대비, 테두리, 도형, 메모 등은 사진마다 따로
"""
import copy
import json
import time

from .util import norm_deg

D = {
    'opt': {'hlock': True, 'prop': True, 'interp': 'smooth', 'unit': 'um', 'fill': 'black'},
    'crop': {'on': True, 'wNm': 500000.0, 'hNm': 500000.0, 'square': True},
    'bar': {'show': True, 'line': True, 'nm': 100000.0, 'style': 'bar', 'thick': 8, 'tick': 25, 'color': '#ffffff', 'outline': 0,
            'outlineColor': '#000000', 'anchor': 'br', 'mx': 40, 'my': 40, 'cx': 1, 'cy': 1, 'shOn': False,
            'shColor': '#000000', 'shAlpha': 0.6, 'shBlur': 6, 'shDx': 3, 'shDy': 3},
    'label': {'show': True, 'text': '', 'unit': 'um', 'size': 40, 'font': 'Arial', 'bold': True, 'pos': 'above',
              'gap': 10, 'color': '#ffffff'},
    'bg': {'on': False, 'color': '#000000', 'alpha': 0.6, 'pad': 15},
    'exp': {'target': 0, 'interp': 'smooth', 'snap': False, 'dpi': 300, 'fmt': 'tiff', 'jpgQ': 0.95, 'tcomp': 'lzw'},
    'shp': {'color': '#ff3b30', 'w': 6, 'hs': 'none', 'he': 'tri', 'hz': 'mm', 'ds': 'solid'},
    'lay': {'cols': 3, 'gapX': 20, 'gapY': 20, 'bg': '#ffffff', 'label': True, 'lstyle': 'a', 'lpos': 'tl',
            'lsize': 10, 'lcolor': '#ffffff', 'lbold': True, 'lfont': 'Arial', 'caps': []},
}
PER = ['crop', 'bar', 'label', 'bg']
SZ = ['bar.thick', 'bar.tick', 'bar.outline', 'bar.mx', 'bar.my', 'label.size', 'label.gap', 'bg.pad',
      'bar.shBlur', 'bar.shDx', 'bar.shDy', 'bd.w']
STOPS = [0, 1000, 1200, 1500, 2000, 2400, 3000, 4000, 5000, 6000]
REC = 2000
CAP0 = {'text': '', 'pos': 'br', 'size': 4, 'color': '#000000', 'gap': 20, 'font': 'Arial', 'bold': False,
        'ital': False, 'dx': None, 'dy': None}
FONTS = ['Arial', 'Helvetica', 'Calibri', 'Times New Roman', 'Verdana']
HEADK = {'s': 2.6, 'm': 3.6, 'l': 5}


def hz_w(h):
    return (h or 'm')[0]


def hz_l(h):
    h = h or 'm'
    return h[1] if len(h) > 1 else h[0]


def msg_add(it, tmpl, *args):
    if not isinstance(it.msg, list):
        it.msg = []
    it.msg.append([tmpl, list(args)])


def msg_set(it, tmpl, *args):
    it.msg = [[tmpl, list(args)]]


def msg_text(it):
    """감지·보정 안내 글씨 (현재 언어로)"""
    from .i18n import tr
    m = it.msg
    if isinstance(m, str):
        return tr(m)
    out = []
    for t, args in m or []:
        a = tuple(tr(x) if isinstance(x, str) else x for x in (args or []))
        try:
            out.append(tr(t) % a if a else tr(t))
        except (TypeError, ValueError):
            out.append(t % a if a else t)
    return ''.join(out)


class Item:
    """사진 한 장의 편집 상태"""
    _uid = 0

    def __init__(self, src, gid, cal_nm=200.0, cal_unit='nm', bd=None):
        Item._uid += 1
        self.id = Item._uid
        self.src = src
        self.path = src.path if src else ''
        self.name = src.name if src else ''
        self.orig = self.name
        self.w = src.w if src else 1
        self.h = src.h if src else 1
        self.cal = {'px': 0.0, 'nm': cal_nm, 'unit': cal_unit}
        self.pos = {'x': self.w / 2, 'y': self.h / 2}
        self.r = {'deg': 0.0}
        self.adj = {'b': 0, 'c': 0}
        self.bd = dict(bd) if bd else {'on': False, 'w': 6, 'color': '#ffffff'}
        self.shapes = []
        self.gid = gid
        self.lay = True
        self.memo = ''
        self.M = None              # 측정선 {x1,y1,x2,y2}
        self.ok = False            # 스케일 값 확인됨
        self.msg = []             # [[한국어 틀, [값…]], …] (화면에 보일 때 번역)
        self.msgWarn = False
        self.meta = None
        self.ruler = None
        self.barBox = None
        self.note = ''
        self.restored = None

    def state(self):
        return [self.cal, self.pos, self.r, self.ok, self.M, self.msg, self.msgWarn, self.adj, self.lay, self.gid,
                self.memo, self.bd, self.name, self.shapes]

    def set_state(self, v):
        self.cal.update(v[0])
        self.pos.update(v[1])
        self.r.update(v[2])
        self.ok = v[3]
        self.M = dict(v[4]) if v[4] else None
        self.msg = v[5]
        self.msgWarn = v[6]
        self.adj.update(v[7] or {'b': 0, 'c': 0})
        self.lay = v[8] is not False
        if v[9]:
            self.gid = v[9]
        self.memo = v[10] or ''
        if v[11]:
            self.bd.update(v[11])
        if v[12]:
            self.name = v[12]
        self.shapes = copy.deepcopy(v[13] or [])


def nmpp(it):
    """원본 1 px = 몇 nm"""
    if not it:
        return None
    c = it.cal
    nm = c['nm'] * {'um': 1000.0, 'mm': 1e6}.get(c['unit'], 1.0)
    return nm / c['px'] if c['px'] > 0 and nm > 0 else None


class Doc:
    """프로그램 전체 상태"""

    def __init__(self, saved=None):
        self.S = copy.deepcopy(D)
        if saved:
            for k in D:
                if isinstance(saved.get(k), dict):
                    self.S[k].update(saved[k])
        self.S['opt']['interp'] = 'smooth'
        self.S['bar']['anchor'] = 'br'
        self.S['bar']['cx'] = 1
        self.S['bar']['cy'] = 1
        if not isinstance(self.S['lay'].get('caps'), list):
            self.S['lay']['caps'] = []
        self.groups = [{'id': 1, 'name': '기본', 'crop': copy.deepcopy(self.S['crop']), 'bar': copy.deepcopy(self.S['bar']),
                        'label': copy.deepcopy(self.S['label']), 'bg': copy.deepcopy(self.S['bg'])}]
        self.gid = 1
        self.items = []
        self.ci = -1
        self.sel = set()
        self.anchor = 0
        self.lastNm, self.lastUnit = 200.0, 'um'
        self.cap_sel = 0
        self.hist_u, self.hist_r, self.hist_last = [], [], None

    # ---------- 기본 조회
    def cur(self):
        return self.items[self.ci] if 0 <= self.ci < len(self.items) else None

    def grp(self, it):
        if it is not None:
            for g in self.groups:
                if g['id'] == it.gid:
                    return g
        return self.groups[0]

    def G(self, it=None):
        """사진의 그룹 설정 (crop·bar·label·bg)"""
        return self.grp(it if it is not None else self.cur())

    def sel_list(self):
        c = self.cur()
        if c:
            self.sel.add(c.id)
        return [it for it in self.items if it.id in self.sel]

    # ---------- 그룹
    def new_group(self, name):
        g0 = self.G()
        self.gid = max(g['id'] for g in self.groups) + 1
        g = {'id': self.gid, 'name': name}
        for k in PER:
            g[k] = copy.deepcopy(g0[k])
        self.groups.append(g)
        return g

    def del_group(self, g):
        if len(self.groups) < 2:
            return
        self.groups.remove(g)
        for it in self.items:
            if it.gid == g['id']:
                it.gid = self.groups[0]['id']

    # ---------- 되돌리기
    def snap(self):
        s = {k: self.S[k] for k in D if k not in PER}
        return json.dumps({'s': s, 'g': self.groups, 'l': [it.id for it in self.items],
                           'p': [it.state() for it in self.items]}, ensure_ascii=False, sort_keys=True)

    def commit(self):
        n = self.snap()
        if self.hist_last is None:
            self.hist_last = n
            return False
        if n == self.hist_last:
            return False
        self.hist_u.append((self.hist_last, self.ci))
        if len(self.hist_u) > 200:
            self.hist_u.pop(0)
        self.hist_r = []
        self.hist_last = n
        return True

    def restore(self, st, idx, registry):
        o = json.loads(st)
        for k in D:
            if k not in PER and k in o['s']:
                self.S[k].clear()
                self.S[k].update(o['s'][k])
        groups = []
        for g in o['g']:
            e = next((x for x in self.groups if x['id'] == g['id']), None)
            if e is None:
                groups.append(g)
                continue
            for k in PER:
                e[k].clear()
                e[k].update(g[k])
            e['name'] = g['name']
            groups.append(e)
        self.groups = groups
        self.items = [registry[i] for i in o['l'] if i in registry]
        for it, v in zip(self.items, o['p']):
            it.set_state(v)
        self.ci = max(0, min(idx, len(self.items) - 1)) if self.items else -1
        self.hist_last = self.snap()

    def reset_hist(self):
        self.hist_u, self.hist_r, self.hist_last = [], [], None

    # ---------- 작업 파일
    def project(self):
        s = {k: self.S[k] for k in D if k not in PER}
        cur = self.cur()
        return {'app': 'large-micrograph-editor', 'type': 'project', 'ver': 1,
                'saved': time.strftime('%Y-%m-%dT%H:%M:%S'), 'settings': s, 'groups': self.groups,
                'current': max(0, self.items.index(cur)) if cur in self.items else 0,
                'items': [{'path': it.path, 'name': it.name, 'orig': it.orig, 'w': it.w, 'h': it.h, 'gid': it.gid,
                           'cal': it.cal, 'pos': it.pos, 'r': it.r, 'ok': it.ok, 'M': it.M, 'msg': it.msg,
                           'msgWarn': it.msgWarn, 'adj': it.adj, 'lay': it.lay, 'memo': it.memo, 'bd': it.bd,
                           'shapes': it.shapes} for it in self.items]}

    def load_settings(self, P):
        for k in D:
            if k not in PER and isinstance(P.get('settings', {}).get(k), dict):
                self.S[k].update(P['settings'][k])
        if isinstance(P.get('groups'), list) and P['groups']:
            gs = []
            for g in P['groups']:
                o = {'id': g['id'], 'name': g.get('name', '')}
                for k in PER:
                    o[k] = copy.deepcopy(D[k])
                    o[k].update(g.get(k) or {})
                gs.append(o)
            self.groups = gs
            self.gid = max(g['id'] for g in gs)


def apply_proj_item(it, x, groups):
    """작업 파일의 사진 설정을 불러온 사진에 적용"""
    if x['w'] != it.w or x['h'] != it.h:
        msg_add(it, ' 작업 파일의 사진 크기(%d × %d)와 달라 저장된 설정을 적용하지 않음.', x['w'], x['h'])
        it.msgWarn = True
        return False
    it.cal.update(x['cal'])
    it.pos.update(x['pos'])
    it.r.update(x['r'])
    it.adj.update(x.get('adj') or {'b': 0, 'c': 0})
    it.name = x.get('name') or it.name
    it.ok = bool(x.get('ok'))
    it.M = dict(x['M']) if x.get('M') else None
    it.msg = list(x.get('msg') or []) if isinstance(x.get('msg'), list) else []
    msg_add(it, ' (작업 파일에서 복원)')
    it.msgWarn = bool(x.get('msgWarn'))
    it.lay = x.get('lay') is not False
    it.shapes = copy.deepcopy(x.get('shapes') or [])
    it.memo = x.get('memo') or ''
    if x.get('bd'):
        it.bd.update(x['bd'])
    it.gid = x['gid'] if any(g['id'] == x.get('gid') for g in groups) else groups[0]['id']
    it.r['deg'] = norm_deg(it.r['deg'])
    return True
