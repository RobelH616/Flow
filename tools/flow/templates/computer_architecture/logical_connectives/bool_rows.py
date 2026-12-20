"""Which input rows make an expression true."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/logical_connectives/bool_rows', 'module': 'Computer Architecture', 'topic': 'Logical Connectives', 'skill': 'boolean-eval', 'engine': 'logic', 'type': 'mcq', 'requires': ['Logical Connectives'], 'framing': 'rows'}
generate = _q.build('boolean', 'rows')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'boolean', 'rows')
