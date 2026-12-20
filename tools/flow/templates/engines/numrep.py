"""Small, strict helpers for fixed-width integer representations."""
from __future__ import annotations

def normalise_bits(s: str) -> str:
    s = str(s).strip().replace(" ", "").replace("_", "")
    if s.lower().startswith("0b"): s = s[2:]
    if not s or any(c not in "01" for c in s): raise ValueError("not a bit pattern")
    return s
def fits(value: int, bits: int) -> bool: return bits > 0 and -(1 << (bits - 1)) <= value <= (1 << (bits - 1)) - 1
def to_twos(value: int, bits: int) -> str:
    if not fits(value, bits): raise ValueError("value does not fit")
    return format(value & ((1 << bits) - 1), f"0{bits}b")
def from_twos(pattern: str) -> int:
    p=normalise_bits(pattern); return int(p,2)-(1<<len(p)) if p[0]=="1" else int(p,2)
def _flags(a,b,result,subtract=False):
    n=len(a); raw=(int(a,2)-int(b,2)) if subtract else (int(a,2)+int(b,2))
    carry=raw<0 if subtract else raw >= (1<<n)
    overflow=(a[0]!=b[0] and result[0]!=a[0]) if subtract else (a[0]==b[0] and result[0]!=a[0])
    return {"sum":result,"carry_out":bool(carry),"overflow":bool(overflow)}
def add(a_pattern: str,b_pattern: str)->dict:
    a,b=normalise_bits(a_pattern),normalise_bits(b_pattern)
    if len(a)!=len(b): raise ValueError("widths differ")
    return _flags(a,b,format((int(a,2)+int(b,2))&((1<<len(a))-1),f"0{len(a)}b"))
def sub(a: str,b: str)->dict:
    a,b=normalise_bits(a),normalise_bits(b)
    if len(a)!=len(b): raise ValueError("widths differ")
    return _flags(a,b,format((int(a,2)-int(b,2))&((1<<len(a))-1),f"0{len(a)}b"),True)
def to_base(n:int,base:int)->str:
    if not 2<=base<=16: raise ValueError("base must be 2..16")
    if n==0:return "0"
    sign,n=("-",-n) if n<0 else ("",n); out=[]; alphabet="0123456789ABCDEF"
    while n: n,r=divmod(n,base);out.append(alphabet[r])
    return sign+"".join(reversed(out))
def from_base(s:str,base:int)->int:
    if not 2<=base<=16: raise ValueError("base must be 2..16")
    s=str(s).strip().upper(); sign=-1 if s.startswith("-") else 1
    if s[:1] in "+-":s=s[1:]
    if not s or any(c not in "0123456789ABCDEF"[:base] for c in s):raise ValueError("invalid digit")
    return sign*int(s,base)
def sign_magnitude(value:int,bits:int)->str:
    if bits<2 or abs(value)>=1<<(bits-1):raise ValueError("value does not fit")
    return ("1" if value<0 else "0")+format(abs(value),f"0{bits-1}b")
def ones_complement(value:int,bits:int)->str:
    if bits<2 or abs(value)>=1<<(bits-1):raise ValueError("value does not fit")
    return format(value if value>=0 else (~abs(value)&((1<<bits)-1)),f"0{bits}b")
def sign_extend(pattern:str,bits:int)->str:
    p=normalise_bits(pattern)
    if bits<len(p):raise ValueError("cannot shrink")
    return p[0]*(bits-len(p))+p
def self_test()->None:
    assert to_twos(-5,8)=="11111011" and from_twos("11111011")==-5 and fits(-8,4) and not fits(8,4)
    assert add("0111","0001")=={"sum":"1000","carry_out":False,"overflow":True}
    assert sub("1000","0001")["overflow"] and to_base(255,16)=="FF" and from_base("FF",16)==255 and sign_extend("101",6)=="111101"
