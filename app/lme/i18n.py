"""화면 글씨 번역 (현미경 사진 편집기와 같은 방식: 한국어 원문을 키로 사용)
- i18n/<언어>.json : 현미경 사진 편집기에서 가져온 번역
- i18n/lme_<언어>.json : 이 프로그램에서 새로 생긴 글씨의 번역
"""
import os
import re
import json

from .util import APP_DIR

LANGS = [('ko', '한국어'), ('en', 'English'), ('es', 'Español'), ('ja', '日本語'), ('zh', '中文')]
_DICTS = {}
_cur = {'lang': 'ko', 'map': None, 're': None, 'rules': []}
_HANGUL = re.compile('[가-힣]')


def _load(lang):
    if lang in _DICTS:
        return _DICTS[lang]
    d = {}
    for fn in (lang + '.json', 'lme_' + lang + '.json'):
        p = os.path.join(APP_DIR, 'i18n', fn)
        try:
            with open(p, encoding='utf-8') as f:
                j = json.load(f)
            rules = d.get('_rules', []) + j.pop('_rules', [])
            d.update(j)
            d['_rules'] = rules
        except FileNotFoundError:
            pass
        except Exception:
            pass
    _DICTS[lang] = d
    return d


def set_lang(lang):
    _cur['lang'] = lang
    if lang == 'ko':
        _cur.update(map=None, re=None, rules=[])
        return
    m = _load(lang)
    keys = sorted((k for k in m if not k.startswith('_') and len(k) > 1), key=len, reverse=True)
    _cur['map'] = m
    _cur['re'] = re.compile('|'.join(re.escape(k) for k in keys)) if keys else None
    rules = []
    for a, b in m.get('_rules', []):
        try:
            rules.append((re.compile(a), re.sub(r'\$(\d)', r'\\\1', b)))
        except re.error:
            pass
    _cur['rules'] = rules


def lang():
    return _cur['lang']


def tr(ko):
    """한국어 글씨를 현재 언어로 바꿈 (번역이 없는 부분은 그대로)"""
    m = _cur['map']
    if not m or not ko or not _HANGUL.search(ko):
        return ko
    k = ko.strip()
    if k in m:
        return ko.replace(k, m[k])
    t = _cur['re'].sub(lambda x: m[x.group(0)], ko) if _cur['re'] else ko
    for rx, b in _cur['rules']:
        t = rx.sub(b, t)
    return re.sub('[가-힣]+', lambda w: m.get(w.group(0), w.group(0)) if len(w.group(0)) == 1 else w.group(0), t)


T = tr
