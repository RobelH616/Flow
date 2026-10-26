import coursework_guard as g

ENTRIES = [
    {"module": "Computer Architecture", "name": "Encrypt", "weight": "30%", "due": "2026-11-26", "ai": "not allowed",
     "triggers": ["encrypt coursework", "encrypt_comb", "key_schedule", "present cipher"],
     "globs": ["**/Coursework/**", "**/encrypt_*.v"], "practice": ["Latches and Flip-Flops"]},
    {"module": "Imperative and Functional Programming", "name": "List assignment", "weight": "10%", "due": "2026-11-05",
     "triggers": ["list assignment"], "globs": ["**/week06/**"], "practice": ["Array Lists"]},
]


def test_blocks_named_coursework_in_a_message():
    hit = g.check("can you help me with my Encrypt coursework part 2?", entries=ENTRIES)
    assert hit["name"] == "Encrypt" and hit["matched"] == "encrypt coursework"
    assert g.check("why does my KEY_SCHEDULE module output X?", entries=ENTRIES)["name"] == "Encrypt"
    assert g.check("stuck on the list assignment insert function", entries=ENTRIES)["name"] == "List assignment"


def test_blocks_by_file_path():
    assert g.check(paths=["Modules/Computer Architecture/Sources/Coursework/Encrypt-question.pdf"], entries=ENTRIES)
    assert g.check(paths=["Practice/CA/003-x/encrypt_iter.v"], entries=ENTRIES)["name"] == "Encrypt"


def test_ordinary_study_is_not_blocked():
    for msg in ["how does public-key encryption work in PGP?", "explain array lists and insert",
                "what is a key in a database table?", "teach me flip-flops"]:
        assert g.check(msg, entries=ENTRIES) is None, msg
    assert g.check(paths=["Practice/Imperative and Functional Programming/001-array-list-add-insert/solution.c"], entries=ENTRIES) is None


def test_decline_offers_practice_links_not_help():
    hit = g.check("encrypt coursework", entries=ENTRIES)
    text = g.decline(hit)
    assert "can't help with assessed work" in text and "#/topic?path=" in text and "Latches%20and%20Flip-Flops" in text


def test_formative_is_guarded_until_its_deadline():
    f = {"module": "Computer Architecture", "name": "Formative exam #1", "kind": "formative", "until": "2999-01-01",
         "triggers": ["formative exam #1"], "globs": [], "practice": ["Truth Tables"]}
    hit = g.check("what's the answer to Q5 on formative exam #1?", entries=[f])
    assert hit and "do it on your own" in g.decline(hit)
    assert g.check("formative exam #1 Q5", entries=[{**f, "until": "2000-01-01"}]) is None   # after the deadline: allowed
