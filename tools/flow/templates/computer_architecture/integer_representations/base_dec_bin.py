"""Decimal to binary."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/integer_representations/base_dec_bin', 'module': 'Computer Architecture', 'topic': 'Integer Representations', 'skill': 'number-bases', 'engine': 'numrep', 'type': 'mcq', 'requires': ['Integer Representations'], 'framing': 'dec_bin'}
generate = _q.build('bases', 'dec_bin')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'bases', 'dec_bin')
