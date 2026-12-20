"""The select value that routes a given input."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/multiplexers_and_demultiplexers/mux_choose', 'module': 'Computer Architecture', 'topic': 'Multiplexers and Demultiplexers', 'skill': 'mux-decoder', 'engine': 'circuit', 'type': 'mcq', 'requires': ['Multiplexers and Demultiplexers'], 'framing': 'choose'}
generate = _q.build('mux', 'choose')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'mux', 'choose')
