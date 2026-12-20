"""How many input rows give out = 1."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/derived_boolean_operators/circuit_count', 'module': 'Computer Architecture', 'topic': 'Derived Boolean Operators', 'skill': 'logic-circuit', 'engine': 'circuit', 'type': 'mcq', 'requires': ['Logical Connectives', 'Derived Boolean Operators'], 'framing': 'count'}
generate = _q.build('circuits', 'count')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'circuits', 'count')
