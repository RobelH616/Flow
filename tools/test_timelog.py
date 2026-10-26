import timelog


def test_build_sittings():
    h = 3600
    # one sitting: 10 min + 20 min + 30 min gaps; then a new sitting 2 h later (10 min)
    assert timelog.build_minutes([0, 20 * 60, 50 * 60, 50 * 60 + 2 * h]) == 10 + 20 + 30 + 10
    assert timelog.build_minutes([]) == 0


def test_study_counts_study_pages_once_per_minute(tmp_path):
    for t, page in ((60, "cards"), (70, "cards"), (130, "paper"), (190, "home"), (250, "usage")):
        timelog.log_activity(tmp_path, page, t)
    assert timelog.study_minutes(tmp_path, 0) == 2      # minute 1 (twice) + minute 2; home/usage aren't study
