"""Question builders for the Computer Architecture templates (one function per skill, several framings each).

Every builder returns params: {"stem", "key", "wrong": {slug: text}, "why": {text: reason}, "worked": markdown}.
Keys are computed with the engines (independently re-checked in each template's self_test); every distractor comes
from a named misconception in templates/misconceptions.py and carries its own reason. Answers are built backwards
(pick the answer, then the question), so there are no rejection loops.
"""
from __future__ import annotations

from flow.templates import misconceptions as mc
from flow.templates.engines import circuit, logic, numrep

M = "Computer Architecture"


def out(stem: str, key, cands: list[tuple[str, object, str]], worked: str, fallbacks: list[tuple[str, object, str]] = ()) -> dict:
    """cands/fallbacks: (misconception function name, wrong value, reason). The first 3 distinct, non-key values win."""
    key = str(key)
    wrong, why, seen = {}, {}, {key.strip()}
    for name, val, reason in list(cands) + list(fallbacks):
        if val is None or name not in mc.REGISTRY:
            continue
        t = str(val).strip()
        slug = mc.slug_of(name)
        if not t or t in seen or slug in wrong:
            continue
        seen.add(t)
        wrong[slug] = t
        why[t] = reason
        if len(wrong) == 3:
            break
    return {"stem": stem, "key": key, "wrong": wrong, "why": why, "worked": worked}


def num_fb(k: int, unit: str = "") -> list:
    """Numeric slips, each a different named misconception (used only when the real traps collide)."""
    return [("off_by_one", f"{k + 1}{unit}", "One too many: recheck the last step."),
            ("counted_from_one", f"{k - 1}{unit}", "One too few: recheck the last step."),
            ("off_by_two", f"{k + 2}{unit}", "Two out: a place value or a row was double counted."),
            ("arithmetic_slip", f"{k - 2}{unit}", "Two out: a step in the working was skipped.")]


def pat_fb(pat: str) -> list:
    n = len(pat)
    return [("inverted_output", mc.inverted_output(pat), "Every bit inverted."),
            ("bit_order_reversed", pat[::-1], "The right bits in the wrong order (least significant first)."),
            ("single_bit_slip", mc.single_bit_slip(pat, -1), "The last bit is wrong: recheck the final step."),
            ("negate_sign_bit_only", mc.negate_sign_bit_only(pat), "The top bit is wrong: recheck the last (most significant) column."),
            ("off_by_one", format((int(pat, 2) + 1) % (1 << n), f"0{n}b"), "One too big: an extra 1 was added."),
            ("counted_from_one", format((int(pat, 2) - 1) % (1 << n), f"0{n}b"), "One too small.")]


def idx_fb(prefix: str, i: int, size: int, w: int = 0) -> list:
    f = (lambda j: format(j % size, f"0{w}b")) if w else (lambda j: f"{prefix}{j % size}")
    return [("counted_from_one", f(i + 1), "Numbering starts at 0: input k selects number k."),
            ("off_by_one", f(i - 1), "One out."),
            ("off_by_two", f(i + 2), "Two out: recheck the binary value."),
            ("inverted_output", f(size - 1 - i), "Every bit of the code inverted.")]


def art(n: int) -> str:
    """'an 8-bit', 'a 4-bit' (said aloud: an eight, an eleven, an eighteen)."""
    return "an" if str(n).startswith("8") or n in (11, 18) else "a"


def width(rng) -> int:
    return rng.choice((4, 6, 8))


# ---------------------------------------------------------------- two's complement
def twos(framing: str, rng) -> dict:
    n = width(rng)
    lo, hi = -(1 << (n - 1)), (1 << (n - 1)) - 1
    if framing == "encode":
        v = -rng.randint(2, -lo)                     # a negative value: the interesting case
        key = numrep.to_twos(v, n)
        mag = format(-v, f"0{n}b")
        return out(f"Write **{v}** as {art(n)} {n}-bit two's complement bit pattern (most significant bit first).", key, [
            ("ones_complement_for_twos", mc.ones_complement_for_twos(v, n), "Inverting the bits of the magnitude gives ones' complement; two's complement then adds 1."),
            ("sign_magnitude_for_twos", mc.sign_magnitude_for_twos(v, n), "That is sign-magnitude: a sign bit in front of the magnitude. Two's complement inverts and adds 1."),
            ("bit_order_reversed", mc.bit_order_reversed(key), "The right bits, written least significant first."),
        ], f"Magnitude {-v} = `{mag}`. Invert every bit: `{mc.negate_by_flip(mag)}`. Add 1: **`{key}`**. "
           f"Check: the MSB weighs {lo}, and {lo} + {int(key[1:], 2)} = {v}.",
           [("read_as_unsigned", format((-v) & ((1 << n) - 1), f"0{n}b"), "That is the magnitude with no sign at all.")] + pat_fb(key))
    if framing == "decode":
        v = -rng.randint(2, -lo)
        pat = numrep.to_twos(v, n)
        return out(f"The {n}-bit two's complement pattern **`{pat}`**: what decimal value does it represent?", v, [
            ("read_as_unsigned", mc.read_as_unsigned(pat), "Read as unsigned: the top bit is worth +2^(n-1) instead of -2^(n-1)."),
            ("msb_as_sign_only", mc.msb_as_sign_only(pat), "Read as sign-magnitude: the top bit as a minus sign and the rest as the size."),
            ("forgot_plus_one", -(int(pat, 2) ^ ((1 << n) - 1)), "Inverted the bits to get the magnitude but forgot to add 1 (ones' complement reading)."),
        ], f"The most significant bit weighs {lo}: {lo} + {int(pat[1:], 2)} = **{v}**. (Or: invert `{pat}` and add 1 to get the magnitude {-v}.)",
           num_fb(v))
    if framing == "range":
        key = f"{lo} to {hi}"
        return out(f"What range of integers can an **{n}-bit** two's complement number represent?", key, [
            ("range_as_unsigned", mc.range_as_unsigned(n), f"That is the unsigned range of {n} bits."),
            ("range_one_bit_short", mc.range_one_bit_short(n), "That is the sign-magnitude / ones' complement range, which has two zeros. Two's complement has one zero, so one extra negative value."),
            ("range_symmetric", mc.range_symmetric(n), f"The positive end is {hi}, not {-lo}: one pattern is used for zero."),
        ], f"The top bit weighs -2^{n - 1} = {lo}; the rest can add at most 2^{n - 1} - 1 = {hi}. So **{key}**.")
    if framing == "negate":
        v = rng.choice([x for x in range(lo + 1, hi + 1) if x not in (-1, 0, 1)])
        pat, key = numrep.to_twos(v, n), numrep.to_twos(-v, n)
        return out(f"The {n}-bit two's complement pattern `{pat}` represents some value x. Which {n}-bit pattern represents **-x**?", key, [
            ("negate_by_flip", mc.negate_by_flip(pat), "Only inverted the bits. Negation in two's complement is invert, then add 1."),
            ("negate_sign_bit_only", mc.negate_sign_bit_only(pat), "Flipping only the top bit is how sign-magnitude negates, not two's complement."),
            ("bit_order_reversed", mc.bit_order_reversed(key), "The right bits, written least significant first."),
        ], f"x = {v}. Invert `{pat}` to get `{mc.negate_by_flip(pat)}`, then add 1: **`{key}`** (= {-v}).", pat_fb(key))
    raise ValueError(framing)


# ---------------------------------------------------------------- number bases
def bases(framing: str, rng) -> dict:
    if framing == "bin_hex":
        hexd = "".join(rng.choice("0123456789ABCDEF") for _ in range(2))
        hexd = ("1" if hexd[0] == "0" else hexd[0]) + hexd[1]
        top = rng.choice(("1", "10", "11"))          # a leading group that isn't 4 bits: grouping direction matters
        hexd = str(int(top, 2)) + hexd
        n = int(hexd, 16)
        b = format(n, "b")
        return out(f"Convert the binary number **`{b}`** to hexadecimal.", hexd, [
            ("group_bits_from_left", mc.group_bits_from_left(b), "Grouped the bits in fours from the left. Groups start at the least significant (right-hand) end; pad the leftmost group with 0s."),
            ("bit_order_reversed", numrep.to_base(int(b[::-1], 2), 16), "Read the bits in reverse order."),
            ("off_by_one", numrep.to_base(n + 1, 16), "One out: check the last group again."),
        ], fallbacks=[("off_by_one", numrep.to_base(n + 16, 16), "The upper hex digit is one too big: recheck that group."),
                      ("counted_from_one", numrep.to_base(n - 16, 16), "The upper hex digit is one too small: recheck that group."),
                      ("single_bit_slip", numrep.to_base(n ^ 2, 16), "One bit was misread in the last group.")],
           worked=f"Group from the right: {' '.join(b.zfill(-(-len(b) // 4) * 4)[i:i + 4] for i in range(0, -(-len(b) // 4) * 4, 4))} → **{hexd}**.")
    if framing == "hex_dec":
        hexd = rng.choice("123456789") + rng.choice("ABCDEF") + rng.choice("0123456789ABCDEF")
        n = int(hexd, 16)
        return out(f"Convert the hexadecimal number **{hexd}** to decimal.", n, [
            ("hex_place_value_ten", mc.hex_place_value_ten(hexd), "Used powers of ten as the place values. Hex places are 16², 16¹, 16⁰."),
            ("hex_letters_as_ten", mc.hex_letters_as_ten(hexd), "Every letter digit was taken as 10; A=10, B=11, … F=15."),
            ("bit_order_reversed", int(hexd[::-1], 16), "Read the digits in reverse order (the last digit is the units)."),
        ], f"{hexd} = {int(hexd[0], 16)}×256 + {int(hexd[1], 16)}×16 + {int(hexd[2], 16)} = **{n}**.", num_fb(n))
    if framing == "dec_bin":
        n = rng.randrange(37, 250)
        b = format(n, "b")
        if b == b[::-1]:
            n += 2
            b = format(n, "b")
        return out(f"Convert the decimal number **{n}** to binary (no leading zeros).", b, [
            ("remainders_not_reversed", mc.remainders_not_reversed(b), "Divided by 2 repeatedly but wrote the remainders in the order found; the first remainder is the LEAST significant bit."),
            ("off_by_one", format(n + 1, "b"), "One out in the last bit."),
            ("wrong_base_weight", format(n - (1 << (len(b) - 2)), "b"), "A place value was skipped: check that the powers of two add up to the number."),
        ], f"{n} = " + " + ".join(str(1 << i) for i in reversed(range(len(b))) if b[len(b) - 1 - i] == "1") + f" → **{b}**.", pat_fb(b))
    raise ValueError(framing)


# ---------------------------------------------------------------- addition, carry and overflow
def _pair(rng, n, want_overflow: bool):
    lo, hi = -(1 << (n - 1)), (1 << (n - 1)) - 1
    if want_overflow:
        if rng.random() < 0.5:
            a = rng.randint(hi // 2 + 1, hi)
            b = rng.randint(hi - a + 1, hi)          # a + b > hi
        else:
            a = rng.randint(lo, lo // 2 - 1)
            b = rng.randint(lo, lo - a - 1)          # a + b < lo
    else:
        a = rng.randint(lo // 2, hi // 2)
        b = rng.randint(lo // 2, hi // 2)
        if a == 0:
            a = -1
        if b == 0:
            b = 1
    return a, b


def overflow(framing: str, rng) -> dict:
    n = rng.choice((4, 6, 8))
    want = rng.random() < 0.5
    a, b = _pair(rng, n, want)
    pa, pb = numrep.to_twos(a, n), numrep.to_twos(b, n)
    r = numrep.add(pa, pb)
    s, c, v = r["sum"], r["carry_out"], r["overflow"]
    worked = (f"`{pa}` ({a}) + `{pb}` ({b}) = `{s}` keeping {n} bits; carry out of the top bit = {int(c)}. "
              f"Signed overflow happens when both operands have the same sign and the result's sign differs: "
              f"here {'it does' if v else 'it does not'} ({a} + {b} = {a + b}, {'outside' if v else 'inside'} {-(1 << (n - 1))}…{(1 << (n - 1)) - 1}).")
    if framing == "result":
        return out(f"Add the {n}-bit two's complement patterns **`{pa}` + `{pb}`**. What {n}-bit pattern is the result?", s, [
            ("kept_carry_bit", mc.kept_carry_bit(pa, pb), f"The result register is {n} bits: the carry out of the top bit is dropped."),
            ("added_without_carries", mc.added_without_carries(pa, pb), "Added each column without carrying into the next (that's XOR, not addition)."),
            ("bit_order_reversed", mc.bit_order_reversed(s), "The right bits, written least significant first."),
        ], worked, pat_fb(s))
    if framing == "flags":
        def show(cc, vv):
            return f"carry out = {int(cc)}, overflow = {int(vv)}"
        cands = [("flags_swapped", show(*mc.flags_swapped(c, v)), "Carry and overflow swapped: carry is about the unsigned result, overflow about the signed one."),
                 ("carry_is_overflow", show(c, c), "Took the carry out as the signed overflow flag. Overflow compares the signs; carry doesn't."),
                 ("overflow_from_result_sign", show(c, mc.overflow_from_result_sign(s)), "A negative result is not overflow by itself: overflow needs same-sign operands and a result of the other sign.")]
        fb = [("overflow_is_carry", show(v, v), "Took the overflow flag as the carry out."),
              ("inverted_output", show(not c, not v), "Both flags inverted."),
              ("single_bit_slip", show(not c, v), f"The carry out of the top column is {int(c)}: redo the top column."),
              ("arithmetic_slip", show(c, not v), f"Overflow is {int(v)}: compare the operands' signs with the result's sign.")]
        return out(f"In {n}-bit two's complement, **`{pa}` + `{pb}`**. What are the carry out of the most significant bit and the signed overflow flag?",
                   show(c, v), cands, worked, fb)
    if framing == "verdict":
        def say(vv, val):
            return f"{'Overflow' if vv else 'No overflow'}: {val}"
        true_val = numrep.from_twos(s)
        key = say(v, f"the result reads as {true_val}" if v else f"{true_val} is correct")
        return out(f"{art(n).capitalize()} {n}-bit two's complement adder computes **{a} + {b}**. Which statement is right?", key, [
            ("carry_is_overflow", say(c, f"the result reads as {true_val}" if c else f"{true_val} is correct") if c != v else None,
             "Judged overflow from the carry out; for signed numbers it's the sign rule that matters."),
            ("read_as_unsigned", say(v, f"the result reads as {int(s, 2)}" if v else f"{int(s, 2)} is correct"),
             "Read the result pattern as unsigned."),
            ("overflow_from_result_sign", say(not v, f"the result reads as {true_val}" if not v else f"{true_val} is correct"),
             "Decided overflow from the result alone (or missed it): compare the operands' signs with the result's."),
        ], worked, [("off_by_one", say(v, f"the result reads as {true_val + 1}" if v else f"{true_val + 1} is correct"), "One out: redo the sum."),
                    ("kept_carry_bit", say(v, f"the result reads as {a + b}"), "With overflow the stored pattern can't hold the true sum.")])
    raise ValueError(framing)


# ---------------------------------------------------------------- Boolean expressions
VARS = ["a", "b", "c"]


def lit(rng, x):
    return x if rng.random() < 0.6 else "¬" + x


def read_once(rng, ops=("∧", "∨", "⊕")) -> str:
    """(L1 op1 L2) op2 L3 over a, b, c each once (never constant)."""
    x, y, z = rng.sample(VARS, 3)
    o1, o2 = rng.choice(ops), rng.choice(ops)
    if o1 == o2 == "⊕":
        o2 = "∧"
    if "⊕" not in (o1, o2) and rng.random() < 0.7:   # most expressions have an xor (gives the xor_as_or trap)
        o1 = "⊕"
    return f"({lit(rng, x)} {o1} {lit(rng, y)}) {o2} {lit(rng, z)}"


def rows_true(expr: str) -> list[tuple]:
    return [tuple(r[v] for v in VARS) for r in ({"a": a, "b": b, "c": c} for a in (0, 1) for b in (0, 1) for c in (0, 1))
            if logic.evaluate(expr, r)]


def fmt_rows(rows) -> str:
    return ", ".join("".join(map(str, r)) for r in rows) if rows else "no row"


def boolean(framing: str, rng) -> dict:
    if framing == "rows":
        e = read_once(rng)
        key = fmt_rows(rows_true(e))
        alt = lambda f: fmt_rows(rows_true(f)) if f else None   # noqa: E731
        comp = [tuple(r) for r in ((a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)) if r not in rows_true(e)]
        return out(f"Let f = **{e}**. For which inputs abc is f = 1? (Each row written as abc.)", key, [
            ("xor_as_or", alt(mc.xor_as_or(e)), "Treated ⊕ as ∨: exclusive or is false when BOTH inputs are 1."),
            ("and_or_swapped", alt(mc.and_or_swapped(e)), "Swapped ∧ and ∨ somewhere."),
            ("inverted_output", fmt_rows(comp), "These are exactly the rows where f = 0."),
        ], f"Work out the bracket first for each of the 8 rows, then the outer connective. f = 1 on: **{key}**.",
           [("off_by_one", fmt_rows(rows_true(e)[1:]) if len(rows_true(e)) > 1 else None, "The first true row was missed."),
            ("counted_from_one", fmt_rows(rows_true(e)[:-1]) if len(rows_true(e)) > 1 else None, "The last true row was missed."),
            ("single_bit_slip", fmt_rows(sorted(set(rows_true(e)) ^ {(1, 1, 1)})), "Row 111 was judged wrongly."),
            ("arithmetic_slip", fmt_rows(sorted(set(rows_true(e)) ^ {(0, 0, 0)})), "Row 000 was judged wrongly.")])
    if framing == "count":
        e = read_once(rng)
        k = len(rows_true(e))
        alt = lambda f: len(rows_true(f)) if f else None   # noqa: E731
        return out(f"Let f = **{e}**. On how many of the 8 rows of its truth table is f = 1?", k, [
            ("xor_as_or", alt(mc.xor_as_or(e)), "Treated ⊕ as ∨: exclusive or is false when both inputs are 1."),
            ("and_or_swapped", alt(mc.and_or_swapped(e)), "Swapped ∧ and ∨."),
            ("inverted_output", 8 - k, "Counted the rows where f = 0."),
        ], f"f = 1 on {fmt_rows(rows_true(e))}: **{k}** rows.",
           num_fb(k))
    if framing == "demorgan":
        x, y = lit(rng, rng.choice(VARS)), None
        y = lit(rng, rng.choice([v for v in VARS if v != x.lstrip("¬")]))
        op = rng.choice(("∧", "∨"))
        flip = "∨" if op == "∧" else "∧"
        key = f"{mc.neg(x)} {flip} {mc.neg(y)}"
        return out(f"Which expression is equivalent to **¬({x} {op} {y})**?", key, [
            ("de_morgan_not_flipped", mc.de_morgan_not_flipped(x, y, op), f"De Morgan: the NOT goes onto each part AND {op} becomes {flip}."),
            ("negated_only_first", mc.negated_only_first(x, y, op), "The NOT must go onto both parts."),
            ("dropped_negation", mc.dropped_negation(x, y, op), "The connective flipped but the negations were dropped."),
        ], f"De Morgan's law: ¬(p {op} q) ≡ ¬p {flip} ¬q. With p = {x}, q = {y} (and ¬¬p = p): **{key}**.")
    raise ValueError(framing)


# ---------------------------------------------------------------- gate-level circuits
GATES = ("AND", "OR", "NAND", "NOR", "XOR")
SYM = {"AND": "∧", "OR": "∨", "XOR": "⊕"}


def netlist(rng) -> dict:
    """g1 = G(x, y), g2 = G(z, y or x), out = G(g1, g2): three gates, uses every input, at least one inverting gate."""
    x, y, z = rng.sample(VARS, 3)
    kinds = [rng.choice(GATES) for _ in range(3)]
    if not any(k in ("NAND", "NOR") for k in kinds):
        kinds[rng.randrange(3)] = rng.choice(("NAND", "NOR"))
    if "XOR" not in kinds and rng.random() < 0.5:
        kinds[[i for i, k in enumerate(kinds) if k not in ("NAND", "NOR")][0] if any(k not in ("NAND", "NOR") for k in kinds) else 0] = "XOR"
    return {"gates": [["g1", kinds[0], [x, y]], ["g2", kinds[1], [z, rng.choice([x, y])]], ["out", kinds[2], ["g1", "g2"]]],
            "outputs": ["out"]}


def misread(net: dict, how: str) -> dict:
    m = {"nand_read_as_and": lambda k: mc.nand_read_as_and(k) or k, "xor_as_or": lambda k: "OR" if k == "XOR" else k}[how]
    return {"gates": [[n, m(k), a] for n, k, a in net["gates"]], "outputs": net["outputs"]}


def run(net, vals):
    w = dict(vals)
    for n, k, a in net["gates"]:
        w[n] = circuit._gate(k, [w[i] for i in a])
    return w


def expr_of(net: dict) -> str:
    e = {}
    for n, k, a in net["gates"]:
        p, q = (e.get(x, x) for x in a)
        if k in SYM:
            e[n] = f"({p} {SYM[k]} {q})"
        else:
            e[n] = f"¬({p} {SYM['AND' if k == 'NAND' else 'OR']} {q})"
    s = e["out"]
    return s[1:-1] if s.startswith("(") and s.endswith(")") else s


def circuits(framing: str, rng) -> dict:
    net = netlist(rng)
    shown = circuit.render({"gates": [tuple(g) for g in net["gates"]], "outputs": ["out"]})
    if framing == "wires":
        vals = {v: rng.randrange(2) for v in VARS}
        w = run(net, vals)
        f = lambda ww: f"g1 = {ww['g1']}, g2 = {ww['g2']}, out = {ww['out']}"   # noqa: E731
        key = f(w)
        bad1, bad2 = run(misread(net, "nand_read_as_and"), vals), run(misread(net, "xor_as_or"), vals)
        inv = dict(w, out=1 - w["out"])
        flipped_g1 = dict(w, g1=1 - w["g1"])
        flipped_g1["out"] = circuit._gate(net["gates"][2][1], [flipped_g1["g1"], w["g2"]])
        return out(f"With a = {vals['a']}, b = {vals['b']}, c = {vals['c']}, find every wire of this circuit:\n\n{shown}", key, [
            ("nand_read_as_and", f(bad1), "Missed an inverting bubble: NAND is NOT-AND, NOR is NOT-OR."),
            ("xor_as_or", f(bad2), "Treated XOR as OR: XOR gives 0 when both inputs are 1."),
            ("inverted_output", f(inv), "The last gate's output was inverted."),
        ], f"Work left to right: g1 = {w['g1']}, g2 = {w['g2']}, then out = **{w['out']}**.",
           [("off_by_one", f(flipped_g1), "g1 was worked out wrongly and carried into out."),
            ("single_bit_slip", f(dict(w, g2=1 - w["g2"])), "g2 is wrong: recheck its gate."),
            ("arithmetic_slip", f(dict(w, g1=1 - w["g1"], g2=1 - w["g2"])), "g1 and g2 both wrong.")])
    if framing == "expr":
        key = expr_of(net)
        differs = lambda x: x if x and not logic.equivalent(x.replace("'", ""), key) else None   # noqa: E731
        return out(f"Which Boolean expression does this circuit compute for `out`?\n\n{shown}", key, [
            ("nand_read_as_and", differs(expr_of(misread(net, "nand_read_as_and"))), "The inverting bubbles on NAND/NOR were dropped."),
            ("xor_as_or", differs(expr_of(misread(net, "xor_as_or"))), "XOR written as OR."),
            ("inverted_output", f"¬({key})", "An extra NOT at the output."),
        ], f"Write g1 and g2 in terms of a, b, c, then substitute them into the last gate: **{key}**.",
           [("and_or_swapped", differs(mc.and_or_swapped(key)), "AND and OR swapped."),
            ("dropped_negation", differs(key.replace("¬", "", 1)) if "¬" in key else None, "A NOT was lost."),
            ("de_morgan_not_flipped", differs(key.replace("¬(", "(", 1).replace("(", "(¬", 1)) if "¬(" in key else None, "The NOT was moved inside without flipping the connective.")])
    if framing == "count":
        rows = [{"a": a, "b": b, "c": c} for a in (0, 1) for b in (0, 1) for c in (0, 1)]
        k = sum(run(net, r)["out"] for r in rows)
        if k <= 1:   # 0 or 1 rows is a give-away count: use the complementary last gate instead (one step, no loop)
            last = net["gates"][2]
            last[1] = {"AND": "NAND", "NAND": "AND", "OR": "NOR", "NOR": "OR", "XOR": "OR"}[last[1]]
            shown = circuit.render({"gates": [tuple(g) for g in net["gates"]], "outputs": ["out"]})
            k = sum(run(net, r)["out"] for r in rows)
        k1 = sum(run(misread(net, "nand_read_as_and"), r)["out"] for r in rows)
        k2 = sum(run(misread(net, "xor_as_or"), r)["out"] for r in rows)
        return out(f"For how many of the 8 input combinations (a, b, c) is `out` = 1?\n\n{shown}", k, [
            ("nand_read_as_and", k1, "Missed an inverting bubble (NAND/NOR)."),
            ("xor_as_or", k2, "Treated XOR as OR."),
            ("inverted_output", 8 - k, "Counted the rows where out = 0."),
        ], f"Tabulate g1, g2 and out for all 8 rows: out = 1 on **{k}** of them.",
           num_fb(k))
    raise ValueError(framing)


# ---------------------------------------------------------------- K-maps
def _term(cube: dict, names) -> str:
    return "".join(v if cube[v] else v + "'" for v in names if v in cube) or "1"


def kmap_case(rng):
    """Build the function backwards from 2-3 random groups (cubes), then ask sympy for its minimal SoP."""
    names = ["a", "b", "c", "d"] if rng.random() < 0.6 else ["a", "b", "c"]
    n = len(names)
    mins = set()
    for _ in range(rng.choice((2, 3))):
        size = rng.choice((1, 2)) if n == 3 else rng.choice((1, 2, 2))
        fixed = rng.sample(names, n - size)
        cube = {v: rng.randrange(2) for v in fixed}
        for m in range(2 ** n):
            bits = {v: (m >> (n - 1 - i)) & 1 for i, v in enumerate(names)}
            if all(bits[v] == cube[v] for v in cube):
                mins.add(m)
    if len(mins) == 2 ** n:
        mins.discard(rng.randrange(2 ** n))
    mins = sorted(mins)
    key = logic.minimal_sop(names, mins)
    return names, mins, key


def _terms(sop: str) -> list[str]:
    return [t.strip() for t in sop.split("+")]


def _lits(t: str) -> list[str]:
    out, i = [], 0
    while i < len(t):
        out.append(t[i] + ("'" if i + 1 < len(t) and t[i + 1] == "'" else ""))
        i += 2 if out[-1].endswith("'") else 1
    return out


def kmap_wrongs(names, mins, key, rng):
    terms = _terms(key)
    i = rng.randrange(len(terms))
    lits = _lits(terms[i])
    cands = []
    if len(terms) > 1:
        cands.append(("missed_group", " + ".join(mc.missed_group(terms, i)), f"The group `{terms[i]}` is missing, so some 1-cells aren't covered."))
    free = [v for v in names if v not in "".join(lits).replace("'", "")]
    if free:   # split the group on a free variable: same function, more terms
        v = free[0]
        split = [terms[i] + v + "'", terms[i] + v] if terms[i] != "1" else [v + "'", v]
        cands.append(("non_minimal_cover", " + ".join(mc.non_minimal_cover(terms, split, i)),
                      f"Covers the same cells, but `{terms[i]}` was split into two smaller groups: not minimal."))
    if len(lits) > 1:
        bigger = "".join(lits[:-1])
        cand = mc.group_too_big(terms, i, bigger)
        if not logic.equivalent(" + ".join(cand), key):
            cands.append(("group_too_big", " + ".join(cand), f"`{bigger}` is too big a group: it covers 0-cells."))
    zeros = [m for m in range(2 ** len(names)) if m not in mins]
    if zeros:
        z = rng.choice(zeros)
        minterm = "".join(v if (z >> (len(names) - 1 - k)) & 1 else v + "'" for k, v in enumerate(names))
        cands.append(("included_maxterm", " + ".join(mc.included_maxterm(terms, minterm)), f"`{minterm}` covers cell {z}, which is a 0."))
    return cands


def _neg_all(t: str) -> str:
    return "".join(x + "'" for x in t)


def grid(names, mins) -> str:
    """The K-map as a table, rows/columns in Gray-code order."""
    gray2, gray1 = ["00", "01", "11", "10"], ["0", "1"]
    rv, cv = (names[:2], names[2:]) if len(names) == 4 else (names[:1], names[1:])
    rows, cols = (gray2 if len(rv) == 2 else gray1), gray2
    head = f"| {''.join(rv)} \\ {''.join(cv)} | " + " | ".join(cols) + " |\n|" + "---|" * (len(cols) + 1) + "\n"
    body = ""
    for r in rows:
        body += f"| **{r}** | " + " | ".join("1" if int(r + c, 2) in mins else "0" for c in cols) + " |\n"
    return head + body


def kmap(framing: str, rng) -> dict:
    names, mins, key = kmap_case(rng)
    nv = len(names)
    sig = f"f({', '.join(names)}) = Σm({', '.join(map(str, mins))})"
    worked = f"Group the 1s into the largest power-of-two rectangles (wrapping round the edges), using as few groups as possible: **{key}**."
    cands = kmap_wrongs(names, mins, key, rng)
    fb = [("and_or_swapped", key.replace(" + ", "") if "+" in key else None, "That is a single product, not a sum of products."),
          ("inverted_output", " + ".join(t.replace("'", "") if "'" in t else _neg_all(t) for t in _terms(key)), "The literals' complements were read off (0s taken as 1s)."),
          ("dropped_negation", key.replace("'", ""), "The primes (complements) were dropped.")]
    if framing == "sigma":
        return out(f"What is the minimal sum-of-products form of **{sig}**? ({names[0]} is the most significant bit.)", key, cands, worked, fb)
    if framing == "grid":
        return out(f"This Karnaugh map shows a function of {', '.join(names)}. What is its minimal sum of products?\n\n{grid(names, mins)}", key, cands, worked, fb)
    if framing == "spot":
        # build backwards: pick what the student's answer is (one of the mistakes, or right); the key names it
        pickable = cands + [("", key, "it is right")]
        kind, bad, reason = pickable[rng.randrange(len(pickable))]
        desc = {"missed_group": "It misses some 1-cells", "non_minimal_cover": "It is equivalent but not minimal",
                "group_too_big": "It also covers some 0-cells", "included_maxterm": "It also covers some 0-cells"}
        k = desc.get(kind, "It is the minimal sum of products")
        opts = ["It misses some 1-cells", "It is equivalent but not minimal", "It also covers some 0-cells",
                "It is the minimal sum of products"]
        others = [o for o in opts if o != k]
        names_for = {"It misses some 1-cells": "missed_group", "It is equivalent but not minimal": "non_minimal_cover",
                     "It also covers some 0-cells": "included_maxterm", "It is the minimal sum of products": "group_too_big"}
        res = out(f"For **{sig}**, a student writes **f = {bad}**. Which is true?", k,
                  [(names_for[o], o, f"No: {reason.rstrip('.')}. The minimal form is {key}.") for o in others],
                  f"The minimal SoP is **{key}**. The student's answer: {reason}")
        return res
    raise ValueError(framing)


# ---------------------------------------------------------------- multiplexers, decoders, encoders
def mux(framing: str, rng) -> dict:
    size, w = rng.choice(((4, 2), (8, 3)))
    sel = rng.randrange(size)
    while format(sel, f"0{w}b") == format(sel, f"0{w}b")[::-1] and framing != "value":
        sel = (sel + 1) % size        # bounded: a palindrome select has a neighbour that isn't one
    bits = format(sel, f"0{w}b")
    sname = "".join(f"S{i}" for i in reversed(range(w)))
    if framing == "route":
        return out(f"{art(size).capitalize()} {size}-to-1 multiplexer has select inputs {sname} = **{bits}**. Which data input reaches the output?", f"D{sel}", [
            ("select_bits_reversed", f"D{mc.select_bits_reversed(sel, w)}" if mc.select_bits_reversed(sel, w) is not None else None,
             f"Read the select bits the wrong way round: {sname[:2]} is the most significant."),
            ("counted_from_one", f"D{mc.counted_from_one(sel, size)}", "The inputs are numbered from D0, so select value k picks Dk."),
            ("off_by_one", f"D{(sel - 1) % size}", "One input out."),
        ], f"{sname} = {bits} is {sel} in binary, so the mux passes **D{sel}**.", idx_fb("D", sel, size))
    if framing == "choose":
        return out(f"For {art(size)} {size}-to-1 multiplexer, what must the select inputs {sname} be for **D{sel}** to reach the output?", bits, [
            ("select_bits_reversed", format(sel, f"0{w}b")[::-1], f"Written least significant bit first; {sname} lists the most significant first."),
            ("counted_from_one", format((sel + 1) % size, f"0{w}b"), "D0 is selected by 0…0, so Dk needs k, not k+1."),
            ("off_by_one", format((sel - 1) % size, f"0{w}b"), "One out."),
        ], f"D{sel} is selected by the binary for {sel}: **{bits}**.", idx_fb("", sel, size, w))
    if framing == "value":
        data = [rng.randrange(2) for _ in range(size)]
        dstr = ", ".join(f"D{i}={d}" for i, d in enumerate(data))
        word = "".join(map(str, data))
        k = f"{data[sel]} (from D{sel})"
        rv = mc.select_bits_reversed(sel, w)
        return out(f"{art(size).capitalize()} {size}-to-1 mux has {dstr} and {sname} = **{bits}**. What is the output, and from which input?", k, [
            ("select_bits_reversed", f"{data[rv]} (from D{rv})" if rv is not None else None, "Select bits read the wrong way round."),
            ("counted_from_one", f"{data[(sel + 1) % size]} (from D{(sel + 1) % size})", "Inputs are numbered from D0."),
            ("inverted_output", f"{1 - data[sel]} (from D{sel})", "A multiplexer passes the input through unchanged: no inversion."),
        ], f"{bits} = {sel}, so the output is D{sel} = **{data[sel]}**. (Data word D0…D{size - 1} = {word}.)",
           [("off_by_one", f"{data[(sel - 1) % size]} (from D{(sel - 1) % size})", "One input out.")])
    raise ValueError(framing)


def coders(framing: str, rng) -> dict:
    code = rng.choice([c for c in range(8) if format(c, "03b") != format(c, "03b")[::-1]])
    bits = format(code, "03b")
    if framing == "active_high":
        rv = mc.select_bits_reversed(code, 3)
        return out(f"An active-high 3-to-8 decoder has inputs A2A1A0 = **{bits}**. Which output is 1?", f"Y{code}", [
            ("select_bits_reversed", f"Y{rv}", "A2 is the most significant input bit."),
            ("counted_from_one", f"Y{(code + 1) % 8}", "Outputs are numbered from Y0: input k drives Yk."),
            ("inverted_output", f"Y{7 - code}", "Every input bit was inverted."),
        ], f"{bits} = {code}, so **Y{code}** is the one output at 1.", idx_fb("Y", code, 8))
    if framing == "active_low":
        word = "".join("0" if i == code else "1" for i in reversed(range(8)))
        rv = mc.select_bits_reversed(code, 3)
        return out(f"A 3-to-8 decoder with **active-low** outputs has A2A1A0 = **{bits}**. What is Y7…Y0?", word, [
            ("active_low_ignored", mc.active_low_ignored(word), "Active-low: the selected line is the 0, all others are 1."),
            ("bit_order_reversed", word[::-1], "Written Y0…Y7 instead of Y7…Y0."),
            ("select_bits_reversed", "".join("0" if i == rv else "1" for i in reversed(range(8))), "A2 is the most significant input bit."),
        ], f"{bits} = {code}: Y{code} = 0 and every other output is 1: **{word}**.")
    if framing == "priority":
        hi = rng.randrange(3, 8)
        lower = [i for i in range(hi) if rng.random() < 0.5] or [rng.randrange(hi)]
        x = "".join("1" if (i == hi or i in lower) else "0" for i in reversed(range(8)))
        key = format(hi, "03b")
        low = mc.lowest_priority_chosen(x)
        return out(f"An 8-to-3 priority encoder (I7 has the highest priority) has inputs I7…I0 = **{x}**. What is its output Y2Y1Y0?", key, [
            ("lowest_priority_chosen", format(low, "03b") if low is not None else None, "Took the lowest set input; the HIGHEST set input wins."),
            ("select_bits_reversed", key[::-1], "Output bits written least significant first."),
            ("counted_from_one", format((hi + 1) % 8, "03b"), "Inputs are numbered from I0."),
        ], f"The highest input at 1 is I{hi}, so the output is {hi} in binary: **{key}**.",
           idx_fb("", hi, 8, 3))
    raise ValueError(framing)


def build(skill: str, framing: str):
    fn = {"twos": twos, "bases": bases, "overflow": overflow, "boolean": boolean, "circuits": circuits, "kmap": kmap,
          "mux": mux, "coders": coders}[skill]
    return lambda rng: fn(framing, rng)


def explain(p: dict, option) -> str:
    if option is None:
        return p["worked"]
    return p["why"].get(str(option).strip(), "Not the answer: compare it with the worked solution.")
