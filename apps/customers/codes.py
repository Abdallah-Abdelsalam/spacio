"""
Simple, easy-to-remember password codes for customers.

Rule: 6-digit numeric code, but we reject:
  - all same digit (000000, 111111, ...)
  - ascending sequences (123456, 234567, ...)
  - descending sequences (987654, ...)
  - leading zeros if the resulting code would be ambiguous (we allow them
    for entropy but keep the code as a zero-padded 6-char string)

Each code is unique within the Customer table for a given "active" customer,
but because codes are short, we don't enforce global uniqueness — collisions
are resolved by phone number at login time.
"""
import random
import string


def _is_predictable(code: str) -> bool:
    # all same digit
    if len(set(code)) == 1:
        return True
    # ascending or descending digits
    digits = [int(c) for c in code]
    diffs = {b - a for a, b in zip(digits, digits[1:])}
    if diffs in ({1}, {-1}):
        return True
    # basic patterns: any AABB, ABAB
    if code[0:2] == code[2:4] or code[0:2] == code[4:6] or code[2:4] == code[4:6]:
        return True
    return False


def generate_customer_code(length: int = 6) -> str:
    """Return a random `length`-digit string that isn't obvious."""
    for _ in range(200):
        code = "".join(random.choices(string.digits, k=length))
        if not _is_predictable(code):
            return code
    # Extremely unlikely — return a random one anyway.
    return "".join(random.choices(string.digits, k=length))
