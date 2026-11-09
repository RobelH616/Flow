"""The learner model: one picture of what the student knows, rebuilt from the vault's own records.

    events.py    every piece of evidence (marked answers, flashcard reviews, diagnosed mistakes) as one stream
    model.py     mastery per topic with uncertainty, forgetting, and the prerequisite graph
    patterns.py  mistakes that recur across topics, and the catalogue of named misconceptions
    cli.py       build / show / explain

Nothing here is a second memory: the model is derived, so deleting Progress/learner/ loses nothing.
"""
