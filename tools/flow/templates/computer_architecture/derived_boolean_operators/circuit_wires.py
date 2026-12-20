"""Every wire of a 3-gate circuit for given inputs."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/derived_boolean_operators/circuit_wires', 'module': 'Computer Architecture', 'topic': 'Derived Boolean Operators', 'skill': 'logic-circuit', 'engine': 'circuit', 'type': 'mcq', 'requires': ['Logical Connectives', 'Derived Boolean Operators'], 'framing': 'wires'}
generate = _q.build('circuits', 'wires')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'circuits', 'wires')
