"""A priority encoder's output."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/decoders_and_encoders/priority_encoder', 'module': 'Computer Architecture', 'topic': 'Decoders and Encoders', 'skill': 'mux-decoder', 'engine': 'circuit', 'type': 'mcq', 'requires': ['Decoders and Encoders'], 'framing': 'priority'}
generate = _q.build('coders', 'priority')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'coders', 'priority')
