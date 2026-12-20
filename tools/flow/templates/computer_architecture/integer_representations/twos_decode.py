"""Read an n-bit two's complement pattern as a value."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/integer_representations/twos_decode', 'module': 'Computer Architecture', 'topic': 'Integer Representations', 'skill': 'twos-complement', 'engine': 'numrep', 'type': 'mcq', 'requires': ['Integer Representations'], 'framing': 'decode'}
generate = _q.build('twos', 'decode')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'twos', 'decode')
