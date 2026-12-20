"""Finite-set and relation predicates."""
def union(a,b):return a|b
def intersection(a,b):return a&b
def difference(a,b):return a-b
def symmetric_difference(a,b):return a^b
def reflexive(r,a):return all((x,x) in r for x in a)
def symmetric(r):return all((y,x) in r for x,y in r)
def antisymmetric(r):return all(x==y or (y,x) not in r for x,y in r)
def transitive(r):return all((x,z) in r for x,y in r for q,z in r if y==q)
def format_set(a):return "{"+", ".join(map(str,sorted(a)))+"}"
def format_relation(r):return "{"+", ".join(f"({x},{y})" for x,y in sorted(r))+"}"
def self_test():
    r={(1,1),(2,2),(1,2),(2,1)};assert reflexive(r,{1,2}) and symmetric(r) and transitive(r) and format_set({3,1})=="{1, 3}"
