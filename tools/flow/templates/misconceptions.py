"""Named misconceptions: every template distractor is made by one of these, so a wrong pick names the wrong idea.

Each function takes the values it needs and returns the WRONG answer a student holding that idea would give
(or None when the idea doesn't produce a different answer for these values: the template then uses another).
The function's name is the misconception slug logged with `mistakes.add --misconception <slug>` (dashes).

Add new ones here (generic, reusable across units); keep each a pure function of its inputs.
"""
from __future__ import annotations

REGISTRY: dict[str, callable] = {}


def misconception(fn):
    REGISTRY[fn.__name__] = fn
    return fn


def slug_of(name: str) -> str:
    return name.replace("_", "-")


def pick(candidates: dict[str, object], key: object, n: int = 3) -> dict[str, str]:
    """{slug: wrong text} from {function_name: value}: drops None, the key, and duplicates; keeps order."""
    out, seen = {}, {str(key).strip()}
    for name, v in candidates.items():
        if v is None:
            continue
        t = str(v).strip()
        if not t or t in seen:
            continue
        seen.add(t)
        out[slug_of(name)] = t
        if len(out) >= n:
            break
    return out


# ---------------------------------------------------------------- counting / indexing
@misconception
def off_by_one(n: int, sign: int = 1):
    return n + sign


@misconception
def forgot_order_matters(n: int, k: int):
    """Counted combinations when order matters (nCk instead of nPk)."""
    from math import comb
    return comb(n, k)


@misconception
def order_matters_wrongly(n: int, k: int):
    from math import perm
    return perm(n, k)


# ---------------------------------------------------------------- logic
@misconception
def and_or_swap(expr: str):
    return expr.translate(str.maketrans({"∧": "∨", "∨": "∧", "·": "+", "+": "·"}))


@misconception
def negation_not_distributed(expr: str):
    """¬(a∧b) read as ¬a∧¬b (De Morgan forgotten): caller passes the wrong form already built."""
    return expr


# ---------------------------------------------------------------- number representation
def _bits(v: int, n: int) -> str:
    return format(v & ((1 << n) - 1), f"0{n}b")


@misconception
def sign_magnitude_for_twos(value: int, bits: int):
    """Wrote the sign-magnitude pattern when two's complement was asked."""
    if value >= 0 or -value >= 1 << (bits - 1):
        return None
    return "1" + format(-value, f"0{bits - 1}b")


@misconception
def ones_complement_for_twos(value: int, bits: int):
    """Inverted the bits but forgot to add 1."""
    if value >= 0:
        return None
    return _bits(~(-value), bits)


@misconception
def forgot_plus_one(value: int, bits: int):
    return ones_complement_for_twos(value, bits)


@misconception
def read_as_unsigned(pattern: str):
    """Read a two's complement pattern as an unsigned number."""
    return int(pattern, 2)


@misconception
def msb_as_sign_only(pattern: str):
    """Read the MSB as a minus sign and the rest as magnitude (sign-magnitude reading)."""
    mag = int(pattern[1:], 2) if len(pattern) > 1 else 0
    return -mag if pattern[0] == "1" else mag


@misconception
def carry_is_overflow(carry: bool, overflow: bool):
    """Treated the carry out as signed overflow."""
    return carry


@misconception
def overflow_is_carry(carry: bool, overflow: bool):
    return overflow


@misconception
def bit_order_reversed(pattern: str):
    return pattern[::-1]


@misconception
def wrong_base_weight(digits: str, base: int):
    """Used base 10 place values for digits written in another base."""
    try:
        return int(digits, 10) if base != 10 else None
    except ValueError:
        return None


# ---------------------------------------------------------------- more number representation
@misconception
def range_as_unsigned(bits: int):
    return f"0 to {(1 << bits) - 1}"


@misconception
def range_symmetric(bits: int):
    """Thought the range is symmetric: -2^(n-1) to +2^(n-1)."""
    return f"{-(1 << (bits - 1))} to {1 << (bits - 1)}"


@misconception
def range_one_bit_short(bits: int):
    """Sign-magnitude / ones' complement range used for two's complement."""
    return f"{-((1 << (bits - 1)) - 1)} to {(1 << (bits - 1)) - 1}"


@misconception
def negate_by_flip(pattern: str):
    """Negated by inverting the bits only (no +1)."""
    return pattern.translate(str.maketrans("01", "10"))


@misconception
def negate_sign_bit_only(pattern: str):
    """Negated by flipping just the most significant bit."""
    return ("0" if pattern[0] == "1" else "1") + pattern[1:]


@misconception
def kept_carry_bit(a: str, b: str):
    """Wrote the n+1-bit sum instead of dropping the carry out of the top bit."""
    s = int(a, 2) + int(b, 2)
    return format(s, "b").zfill(len(a)) if s >= 1 << len(a) else None


@misconception
def added_without_carries(a: str, b: str):
    """Added column by column but forgot to carry (bitwise XOR)."""
    return format(int(a, 2) ^ int(b, 2), f"0{len(a)}b")


@misconception
def overflow_from_result_sign(result: str):
    """Called it overflow because the result's top bit is 1 (negative)."""
    return result[0] == "1"


@misconception
def flags_swapped(carry: bool, overflow: bool):
    return (overflow, carry)


@misconception
def group_bits_from_left(bits: str):
    """Grouped binary digits into fours from the LEFT (no padding on the left), then read each group as hex."""
    groups = [bits[i:i + 4] for i in range(0, len(bits), 4)]
    return "".join("0123456789ABCDEF"[int(g, 2)] for g in groups)


@misconception
def hex_place_value_ten(hexdigits: str):
    """Read hex digits with powers of ten as place values."""
    return sum(int(d, 16) * 10 ** i for i, d in enumerate(reversed(hexdigits)))


@misconception
def remainders_not_reversed(bits: str):
    """Repeated division by 2, but the remainders were written top to bottom (not reversed)."""
    return bits[::-1]


@misconception
def hex_letters_as_ten(hexdigits: str):
    """Treated every letter digit A-F as 10."""
    return sum((10 if d.isalpha() else int(d)) * 16 ** i for i, d in enumerate(reversed(hexdigits.upper())))


@misconception
def counted_from_one(index: int, size: int):
    """Numbered the inputs/outputs from 1, so picked the neighbour of the right one."""
    return (index + 1) % size


@misconception
def select_bits_reversed(index: int, width: int):
    """Read the select / input bits least significant first."""
    r = int(format(index, f"0{width}b")[::-1], 2)
    return r if r != index else None


@misconception
def active_low_ignored(onehot: str):
    """Treated active-low outputs as active-high: the active line is the 1, not the 0."""
    return onehot.translate(str.maketrans("01", "10"))


@misconception
def lowest_priority_chosen(bits: str):
    """A priority encoder outputs the HIGHEST set input; this picks the lowest."""
    ones = [len(bits) - 1 - i for i, c in enumerate(bits) if c == "1"]
    return min(ones) if ones else None


@misconception
def off_by_two(n: int):
    return n + 2


@misconception
def arithmetic_slip(n: int):
    """A slip in the working (one step done wrong): lands two below."""
    return n - 2


@misconception
def single_bit_slip(pattern: str, i: int = -1):
    """One bit wrong in the working."""
    i = i % len(pattern)
    return pattern[:i] + ("0" if pattern[i] == "1" else "1") + pattern[i + 1:]


# ---------------------------------------------------------------- logic (expression strings, course symbols)
@misconception
def xor_as_or(expr: str):
    """Read exclusive or as inclusive or."""
    return expr.replace("⊕", "∨") if "⊕" in expr else None


@misconception
def and_or_swapped(expr: str):
    out = expr.translate(str.maketrans({"∧": "∨", "∨": "∧"}))
    return out if out != expr else None


@misconception
def de_morgan_not_flipped(x: str, y: str, op: str):
    """Pushed the NOT inside but kept the same connective: ¬(x ∧ y) -> ¬x ∧ ¬y."""
    return f"{neg(x)} {op} {neg(y)}"


@misconception
def negated_only_first(x: str, y: str, op: str):
    flip = "∨" if op == "∧" else "∧"
    return f"{neg(x)} {flip} {y}"


@misconception
def dropped_negation(x: str, y: str, op: str):
    flip = "∨" if op == "∧" else "∧"
    return f"{x} {flip} {y}"


@misconception
def inverted_output(value):
    """Gave the complement of the right answer (an inverting bubble missed or added at the output)."""
    if isinstance(value, str) and set(value) <= {"0", "1"}:
        return value.translate(str.maketrans("01", "10"))
    return None


@misconception
def nand_read_as_and(kind: str):
    """Ignored the inverting bubble on NAND/NOR gates."""
    return {"NAND": "AND", "NOR": "OR"}.get(kind)


# ---------------------------------------------------------------- K-maps (term lists in a'b + c notation)
@misconception
def missed_group(terms: list[str], i: int):
    """Left one group (implicant) out, so some 1-cells aren't covered."""
    return [t for k, t in enumerate(terms) if k != i] if len(terms) > 1 else None


@misconception
def non_minimal_cover(terms: list[str], split: list[str], i: int):
    """Covered a group with two smaller groups: the same function but not minimal."""
    return terms[:i] + split + terms[i + 1:]


@misconception
def group_too_big(terms: list[str], i: int, bigger: str):
    """Made a group too large (dropped a literal), so it covers 0-cells too."""
    return terms[:i] + [bigger] + terms[i + 1:]


@misconception
def included_maxterm(terms: list[str], extra: str):
    """Added a group that covers a 0-cell."""
    return terms + [extra]


def neg(x: str) -> str:
    """¬ in front of a literal, cancelling a double negation."""
    return x[1:] if x.startswith("¬") else "¬" + x


# ---------------------------------------------------------------- code lines (Parsons broken lines, engines/parsons.py)
@misconception
def increment_direction(line: str):
    return line.replace("++", "--", 1)


@misconception
def comparison_reversed(line: str):
    return line.replace(" > ", " @@ ").replace(" < ", " > ").replace(" @@ ", " < ")


@misconception
def sign_slip(line: str):
    return line.replace(" + ", " - ", 1)


@misconception
def fold_direction(line: str):
    return line.replace("foldr", "@@").replace("foldl", "foldr").replace("@@", "foldl")


@misconception
def base_case_value(line: str):
    return line.replace("= 0", "= 1", 1)


@misconception
def index_from_one(line: str):
    return line.replace("[0]", "[1]", 1)


@misconception
def return_wrong_variable(line: str, other: str = "x"):
    import re
    return re.sub(r"return \w+;", f"return {other};", line, count=1)
