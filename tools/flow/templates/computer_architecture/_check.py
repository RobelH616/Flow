"""Independent self-tests for the Computer Architecture templates: each stem is parsed back and the key recomputed in
plain Python (not with the engines the builders used), so a wrong engine or builder can't pass its own test."""
from __future__ import annotations

import itertools
import random
import re

ROWS3 = list(itertools.product((0, 1), repeat=3))


def py_bool(expr: str, env: dict) -> int:
    """Evaluate a course-notation expression (¬ ∧ ∨ ⊕, brackets) with a small recursive parser of its own.
    Precedence: ¬, then ∧, then ⊕, then ∨."""
    toks = [t for t in re.findall(r"[a-z]|[01]|[¬∧∨⊕()]", expr)]
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        pos[0] += 1
        return toks[pos[0] - 1]

    def atom():
        t = take()
        if t == "¬":
            return 1 - atom()
        if t == "(":
            v = disj()
            assert take() == ")"
            return v
        return env[t] if t in env else int(t)

    def conj():
        v = atom()
        while peek() == "∧":
            take()
            v &= atom()
        return v

    def xor():
        v = conj()
        while peek() == "⊕":
            take()
            v ^= conj()
        return v

    def disj():
        v = xor()
        while peek() == "∨":
            take()
            v |= xor()
        return v

    v = disj()
    assert pos[0] == len(toks), f"unparsed: {expr}"
    return v


def sop_val(sop: str, names, m: int) -> int:
    n = len(names)
    bits = {v: (m >> (n - 1 - i)) & 1 for i, v in enumerate(names)}
    for t in sop.split("+"):
        t = t.strip()
        ok, i = True, 0
        while i < len(t):
            v = t[i]
            neg = i + 1 < len(t) and t[i + 1] == "'"
            ok &= bits[v] == (0 if neg else 1)
            i += 2 if neg else 1
        if ok:
            return 1
    return 0


def literals(sop: str) -> int:
    return len(re.findall(r"[a-z]", sop))


def gate(k, xs):
    a, b = xs
    return {"AND": a & b, "OR": a | b, "NAND": 1 - (a & b), "NOR": 1 - (a | b), "XOR": a ^ b}[k]


def parse_net(stem: str):
    return [(n, k, [x.strip() for x in a.split(",")]) for n, k, a in re.findall(r"- (\w+) = ([A-Z]+)\(([^)]*)\)", stem)]


def net_eval(net, env):
    w = dict(env)
    for n, k, a in net:
        w[n] = gate(k, [w[x] for x in a])
    return w


def num(s):
    return int(re.search(r"-?\d+", s).group(0))


def check(skill: str, framing: str, p: dict):
    st, key = p["stem"], p["key"]
    if skill == "twos":
        n = int(re.search(r"(\d+)-bit", st).group(1))
        if framing == "encode":
            v = int(re.search(r"\*\*(-?\d+)\*\*", st).group(1))
            assert key == format(v % (1 << n), f"0{n}b"), (st, key)
        elif framing == "decode":
            pat = re.search(r"`([01]+)`", st).group(1)
            assert int(key) == int(pat, 2) - (1 << n) * (pat[0] == "1")
        elif framing == "range":
            assert key == f"{-(2 ** (n - 1))} to {2 ** (n - 1) - 1}"
        elif framing == "negate":
            pat = re.search(r"`([01]+)`", st).group(1)
            x = int(pat, 2) - (1 << n) * (pat[0] == "1")
            assert key == format((-x) % (1 << n), f"0{n}b")
    elif skill == "bases":
        if framing == "bin_hex":
            assert key == format(int(re.search(r"`([01]+)`", st).group(1), 2), "X")
        elif framing == "hex_dec":
            assert int(key) == int(re.search(r"\*\*([0-9A-F]+)\*\*", st).group(1), 16)
        elif framing == "dec_bin":
            assert key == format(int(re.search(r"\*\*(\d+)\*\*", st).group(1)), "b")
    elif skill == "overflow":
        n = int(re.search(r"(\d+)-bit", st).group(1))
        pats = re.findall(r"`([01]+)`", st)
        if pats:
            a, b = (int(x, 2) - (1 << n) * (x[0] == "1") for x in pats)
        else:
            a, b = (int(x) for x in re.findall(r"\*\*(-?\d+) \+ (-?\d+)\*\*", st)[0])
        s = (a + b) % (1 << n)
        sv = s - (1 << n) * (s >> (n - 1))
        ov = not (-(1 << (n - 1)) <= a + b < (1 << (n - 1)))
        carry = ((a % (1 << n)) + (b % (1 << n))) >= (1 << n)
        if framing == "result":
            assert key == format(s, f"0{n}b")
        elif framing == "flags":
            assert key == f"carry out = {int(carry)}, overflow = {int(ov)}"
        elif framing == "verdict":
            assert key.startswith("Overflow" if ov else "No overflow") and str(sv) in key
    elif skill == "boolean":
        if framing in ("rows", "count"):
            e = re.search(r"f = \*\*(.+?)\*\*", st).group(1)
            t = [r for r in ROWS3 if py_bool(e, dict(zip("abc", r)))]
            if framing == "rows":
                assert key == ", ".join("".join(map(str, r)) for r in t)
            else:
                assert int(key) == len(t)
        else:
            e = re.search(r"\*\*(.+)\*\*", st).group(1)
            tt = lambda x: [py_bool(x, dict(zip("abc", r))) for r in ROWS3]   # noqa: E731
            assert tt(key) == tt(e)
            assert all(tt(w) != tt(e) for w in p["wrong"].values()), "a distractor is equivalent"
    elif skill == "circuits":
        net = parse_net(st)
        assert len(net) == 3
        if framing == "wires":
            env = {v: int(x) for v, x in re.findall(r"([abc]) = ([01])", st.split("\n")[0])}
            w = net_eval(net, env)
            assert key == f"g1 = {w['g1']}, g2 = {w['g2']}, out = {w['out']}"
        elif framing == "count":
            assert int(key) == sum(net_eval(net, dict(zip("abc", r)))["out"] for r in ROWS3)
        elif framing == "expr":
            outs = [net_eval(net, dict(zip("abc", r)))["out"] for r in ROWS3]
            tt = lambda x: [py_bool(x, dict(zip("abc", r))) for r in ROWS3]   # noqa: E731
            assert tt(key) == outs
            assert all(tt(w) != outs for w in p["wrong"].values()), "a distractor computes the same function"
    elif skill == "kmap":
        if framing == "grid":
            head = re.search(r"\| (\w+) \\ (\w+) \|", st)
            names = list(head.group(1) + head.group(2))
            mins = set()
            for r, cells in re.findall(r"\| \*\*([01]+)\*\* \| ([01 |]+)\|", st):
                cols = ["00", "01", "11", "10"]
                for c, v in zip(cols, [x.strip() for x in cells.split("|") if x.strip()]):
                    if v == "1":
                        mins.add(int(r + c, 2))
        else:
            names = re.search(r"f\(([a-d, ]+)\)", st).group(1).replace(" ", "").split(",")
            mins = {int(x) for x in re.search(r"Σm\(([\d, ]+)\)", st).group(1).split(",")}
        n = len(names)
        f = lambda s: {m for m in range(2 ** n) if sop_val(s, names, m)}   # noqa: E731
        if framing == "spot":
            bad = re.search(r"f = (.+?)\*\*", st).group(1)
            got = f(bad)
            if not mins <= got:
                assert key == "It misses some 1-cells", (st, key)
            elif got - mins:
                assert key == "It also covers some 0-cells", (st, key)
            else:
                assert key in ("It is equivalent but not minimal", "It is the minimal sum of products"), (st, key)
            return
        assert f(key) == mins, (st, key)
        for w in p["wrong"].values():
            assert f(w) != mins or literals(w) > literals(key), f"distractor {w} is also a minimal cover"
    elif skill == "mux":
        w = 2 if "4-to-1" in st else 3
        if framing == "route":
            sel = int(re.search(r"\*\*([01]+)\*\*", st).group(1), 2)
            assert key == f"D{sel}"
        elif framing == "choose":
            k = int(re.search(r"\*\*D(\d+)\*\*", st).group(1))
            assert key == format(k, f"0{w}b")
        else:
            data = {int(i): int(d) for i, d in re.findall(r"D(\d+)=([01])", st)}
            sel = int(re.search(r"\*\*([01]+)\*\*", st).group(1), 2)
            assert key == f"{data[sel]} (from D{sel})"
    elif skill == "coders":
        if framing == "priority":
            x = re.search(r"\*\*([01]{8})\*\*", st).group(1)
            assert key == format(7 - x.index("1"), "03b")
        else:
            c = int(re.search(r"\*\*([01]{3})\*\*", st).group(1), 2)
            if framing == "active_high":
                assert key == f"Y{c}"
            else:
                assert key == "".join("0" if i == c else "1" for i in reversed(range(8)))


def run(generate, skill: str, framing: str, seeds: int = 200):
    for s in range(seeds):
        p = generate(random.Random(s))
        assert str(p["key"]).strip(), f"seed {s}: empty key"
        ws = list(p["wrong"].values())
        assert len(ws) >= 3, f"seed {s}: only {len(ws)} distractors: {p['stem'][:80]}"
        assert len(set(ws)) == len(ws) and str(p["key"]) not in ws, f"seed {s}: distractor repeats or equals the key"
        assert all(p["why"].get(w) for w in ws), f"seed {s}: a distractor has no reason"
        assert p["worked"].strip()
        try:
            check(skill, framing, p)
        except AssertionError as e:
            raise AssertionError(f"seed {s}: {e}") from None
