"""De Morgan: the equivalent of a negated conjunction/disjunction."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/boolean_algebra_axioms/bool_demorgan', 'module': 'Computer Architecture', 'topic': 'Boolean Algebra Axioms', 'skill': 'boolean-eval', 'engine': 'logic', 'type': 'mcq', 'requires': ['Logical Connectives', 'Boolean Algebra Axioms'], 'framing': 'demorgan'}
generate = _q.build('boolean', 'demorgan')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'boolean', 'demorgan')
