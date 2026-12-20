"""The Boolean expression a circuit computes."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/derived_boolean_operators/circuit_expr', 'module': 'Computer Architecture', 'topic': 'Derived Boolean Operators', 'skill': 'logic-circuit', 'engine': 'circuit', 'type': 'mcq', 'requires': ['Logical Connectives', 'Derived Boolean Operators'], 'framing': 'expr'}
generate = _q.build('circuits', 'expr')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'circuits', 'expr')
