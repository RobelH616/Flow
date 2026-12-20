"""The range of n-bit two's complement."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/integer_representations/twos_range', 'module': 'Computer Architecture', 'topic': 'Integer Representations', 'skill': 'twos-complement', 'engine': 'numrep', 'type': 'mcq', 'requires': ['Integer Representations'], 'framing': 'range'}
generate = _q.build('twos', 'range')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'twos', 'range')
