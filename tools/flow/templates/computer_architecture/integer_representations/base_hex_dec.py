"""Hexadecimal to decimal."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/integer_representations/base_hex_dec', 'module': 'Computer Architecture', 'topic': 'Integer Representations', 'skill': 'number-bases', 'engine': 'numrep', 'type': 'mcq', 'requires': ['Integer Representations'], 'framing': 'hex_dec'}
generate = _q.build('bases', 'hex_dec')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'bases', 'hex_dec')
