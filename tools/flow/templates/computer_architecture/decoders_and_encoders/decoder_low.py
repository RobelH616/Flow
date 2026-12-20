"""The output word of an active-low decoder."""
from flow.templates.computer_architecture import _check, _q

META = {'id': 'computer_architecture/decoders_and_encoders/decoder_low', 'module': 'Computer Architecture', 'topic': 'Decoders and Encoders', 'skill': 'mux-decoder', 'engine': 'circuit', 'type': 'mcq', 'requires': ['Decoders and Encoders'], 'framing': 'active_low'}
generate = _q.build('coders', 'active_low')


def render(p):
    return p["stem"]


def answer(p):
    return p["key"]


def distractors(p):
    return p["wrong"]


def explain(p, option):
    return _q.explain(p, option)


def self_test():
    _check.run(generate, 'coders', 'active_low')
