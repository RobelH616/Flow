"""Negate a two's complement pattern."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/integer_representations/twos_negate', 'module': 'Computer Architecture', 'topic': 'Integer Representations', 'skill': 'twos-complement', 'engine': 'numrep', 'type': 'mcq', 'requires': ['Integer Representations'], 'framing': 'negate'}
generate = _q.build('twos', 'negate')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'twos', 'negate')
