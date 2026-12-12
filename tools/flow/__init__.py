"""Flow: the one-page learning flow (Learn now; Review and Cram in later phases).

Modules here hold the logic; hub.py only has thin /api/flow/* routes that call them.
  ideas.py    a topic's note split into ordered, atomic ideas with stable ids (the "nothing skipped" backbone)
  cards.py    teach and check cards for an idea: bank MCQs first, then cached generated cards, then the note itself
  grade.py    fast grading of written answers (tool-less Claude call, two votes, a third on disagreement)
  record.py   the only place Flow writes records (results.jsonl, mistakes.json)
  session.py  the Learn state machine: teach -> check, re-asks, mastery gating, test-out, boss round
"""
