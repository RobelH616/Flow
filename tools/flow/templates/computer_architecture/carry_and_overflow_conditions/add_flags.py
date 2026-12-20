"""Carry out vs signed overflow after an addition."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/carry_and_overflow_conditions/add_flags', 'module': 'Computer Architecture', 'topic': 'Carry and Overflow Conditions', 'skill': 'overflow', 'engine': 'numrep', 'type': 'mcq', 'requires': ['Integer Representations', 'Carry and Overflow Conditions'], 'framing': 'flags'}
generate = _q.build('overflow', 'flags')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'overflow', 'flags')
