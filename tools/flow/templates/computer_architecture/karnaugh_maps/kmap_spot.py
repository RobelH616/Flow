"""Spot what is wrong with a student's K-map answer."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/karnaugh_maps/kmap_spot', 'module': 'Computer Architecture', 'topic': 'Karnaugh Maps', 'skill': 'kmap-minimise', 'engine': 'logic', 'type': 'mcq', 'requires': ['Normal Forms (SoP and PoS)', 'Karnaugh Maps'], 'framing': 'spot'}
generate = _q.build('kmap', 'spot')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'kmap', 'spot')
