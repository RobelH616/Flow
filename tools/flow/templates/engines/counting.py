"""Counting and exact small-probability helpers."""
from fractions import Fraction
from math import comb,perm
def perms(n,k):return perm(n,k)
def combs(n,k):return comb(n,k)
def with_repetition(n,k):return n**k
def without_repetition(n,k):return perm(n,k)
def pigeonhole(items,boxes):return (items+boxes-1)//boxes
def probability(favourable,total):return Fraction(favourable,total)
def independent(a,b):return a*b
def conditional(intersection,given):return Fraction(intersection,given)
def self_test():assert perms(5,2)==20 and combs(5,2)==10 and pigeonhole(10,3)==4 and probability(1,4)+probability(1,4)==Fraction(1,2)
