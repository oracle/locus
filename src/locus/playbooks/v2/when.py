# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``when`` language of a playbook branch: a small, safe condition grammar.

Ported from the registry (``locus_registry.definitions.when``), which parses every
``when`` at publish; this copy evaluates them at run time, wherever the run's loop is (the
gateway, or a box runner). Every copy must agree on every condition, so
``tests/unit/playbooks_v2/test_when.py`` runs the registry's own test vectors here. Change
one and change the others in the same breath.

A branch is taken when its ``when`` holds against the branching step's outputs. The
grammar has comparisons, ``AND`` / ``OR`` / ``NOT``, parentheses, dotted paths and
quoted literals, and adds the four words authored playbooks actually use:
``contains``, ``equals``, ``is empty`` and ``always``::

    selected_branch_ids contains tx_locking
    outputs.router.scope == 'CLUSTER-WIDE' AND outputs.router.error_count > 10
    NOT (findings is empty)
    always

Nothing here calls ``eval``. A condition is tokenized and parsed into a small tree
once, at publish time, so an author learns about a typo then rather than when a run
reaches the branch; :func:`evaluate_when` walks that tree and never raises.

Two rules worth knowing:

* On the left of any operator, and on either side of a symbolic one (``==``, ``!=``,
  ``>``, ``<``, ``>=``, ``<=``), a bare word is a **path** into the context.
  On the right of ``contains`` and ``equals`` a bare word is a **literal**:
  ``selected_branch_ids contains tx_locking`` means the string ``"tx_locking"``.
* A path that does not resolve is ``null``. Ordering comparisons against ``null`` (or
  between values that cannot be ordered) are false, never an error.

**Withheld values.** A run restored from a trace kept under ``metadata_only`` custody
does not have the outputs of the steps it closed before it moved: the trace holds a digest
(``{"redacted": true, "sha256": ..., "bytes": ...}``, the gateway's ``persist._digest``) in
their place. Those read as :data:`UNAVAILABLE`, and :func:`when_verdict` answers a
condition that reads one -- any path that resolves to a withheld value, passes through one
or holds one -- with :data:`UNKNOWN`, never true or false: a digest is not the data it
digests, and ``null`` would be a lie about it. :func:`evaluate_when` keeps its yes/no
answer (unknown is not true).

**Typed values.** The runtime puts a typed field's value in the context as a typed value
(:func:`locus.playbooks.v2.fields.typed_value`), and comparisons honour the type:

* a :class:`Money` value compares by its amount -- with a number (``inputs.amount >
  10000``) or with money in the same currency. Ordering two amounts in different
  currencies is :data:`UNKNOWN` (the run holds rather than guess at an exchange rate);
  they are never equal. Its parts read as paths (``inputs.amount.currency``);
* a :class:`Day` value (a date) compares chronologically with another date, or with a
  date written ``'YYYY-MM-DD'``; ordered against anything else it is false;
* a number compares numerically, as it always has.

A context with no typed value in it is evaluated exactly as the registry's copy does.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any


#: The longest condition accepted. A branch condition is one line an author reads.
MAX_WHEN_LENGTH = 500
#: The deepest nesting of parentheses and NOTs accepted.
MAX_WHEN_DEPTH = 32
#: How deep a value is searched for a withheld member before it is taken as withheld.
_MAX_VALUE_DEPTH = 64

#: What :func:`when_verdict` answers.
TRUE = "true"
FALSE = "false"
UNKNOWN = "unknown"

_KEYWORDS = frozenset(
    {"and", "or", "not", "contains", "equals", "is", "empty", "always", "true", "false", "null"}
)

_TOKEN = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<string>'[^']*'|"[^"]*")
  | (?P<number>-?\d+(?:\.\d+)?(?![A-Za-z_]))
  | (?P<op>==|!=|>=|<=|>|<)
  | (?P<lparen>\()
  | (?P<rparen>\))
  | (?P<word>[A-Za-z_][A-Za-z0-9_\-]*(?:\.[A-Za-z0-9_\-]+)*)
    """,
    re.VERBOSE,
)


class WhenSyntaxError(ValueError):
    """A ``when`` condition that does not parse; the message names where."""


@dataclass(frozen=True)
class _Token:
    kind: str  # string | number | op | lparen | rparen | word | keyword
    text: str
    pos: int


# ── the tree ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Path:
    """A dotted path into the evaluation context."""

    dotted: str


@dataclass(frozen=True)
class Literal:
    """A literal value: string, number, true, false or null."""

    value: str | int | float | bool | None


Operand = Path | Literal


@dataclass(frozen=True)
class Always:
    """``always``: the branch is unconditional."""


@dataclass(frozen=True)
class Truthy:
    """A bare operand: true when its value is truthy."""

    operand: Operand


@dataclass(frozen=True)
class Compare:
    """``left OP right`` with a symbolic operator (``equals`` is ``==``)."""

    op: str
    left: Operand
    right: Operand


@dataclass(frozen=True)
class Contains:
    """``left contains right``: membership in a list, a key of a mapping, or a substring."""

    left: Operand
    right: Operand


@dataclass(frozen=True)
class Empty:
    """``operand is empty`` / ``operand is not empty``."""

    operand: Operand
    negate: bool


@dataclass(frozen=True)
class Not:
    operand: Node


@dataclass(frozen=True)
class AllOf:
    operands: tuple[Node, ...]


@dataclass(frozen=True)
class AnyOf:
    operands: tuple[Node, ...]


Node = Always | Truthy | Compare | Contains | Empty | Not | AllOf | AnyOf


# ── parsing ──────────────────────────────────────────────────────────────────


def _tokenize(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    pos = 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if match is None:
            raise WhenSyntaxError(f"unexpected {text[pos]!r} at position {pos}")
        kind = match.lastgroup or ""
        value = match.group()
        if kind != "ws":
            if kind == "word" and value.lower() in _KEYWORDS:
                kind = "keyword"
                value = value.lower()
            tokens.append(_Token(kind, value, pos))
        pos = match.end()
    return tokens


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokenize(text)
        self.i = 0
        self.depth = 0

    def peek(self) -> _Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def keyword(self, *words: str) -> bool:
        tok = self.peek()
        return tok is not None and tok.kind == "keyword" and tok.text in words

    def take(self) -> _Token:
        # Every caller has peeked first, so there is a token to take.
        tok = self.tokens[self.i]
        self.i += 1
        return tok

    def fail(self, what: str) -> WhenSyntaxError:
        tok = self.peek()
        where = f"{tok.text!r} at position {tok.pos}" if tok else "the end"
        return WhenSyntaxError(f"expected {what}, found {where}")

    def parse(self) -> Node:
        if not self.tokens:
            raise WhenSyntaxError("the condition is empty")
        node = self.or_expr()
        if self.peek() is not None:
            raise self.fail("AND, OR or the end of the condition")
        return node

    def nest(self) -> None:
        self.depth += 1
        if self.depth > MAX_WHEN_DEPTH:
            raise WhenSyntaxError(f"the condition nests deeper than {MAX_WHEN_DEPTH}")

    def or_expr(self) -> Node:
        parts = [self.and_expr()]
        while self.keyword("or"):
            self.take()
            parts.append(self.and_expr())
        return parts[0] if len(parts) == 1 else AnyOf(tuple(parts))

    def and_expr(self) -> Node:
        parts = [self.not_expr()]
        while self.keyword("and"):
            self.take()
            parts.append(self.not_expr())
        return parts[0] if len(parts) == 1 else AllOf(tuple(parts))

    def not_expr(self) -> Node:
        if self.keyword("not"):
            self.take()
            self.nest()
            node = Not(self.not_expr())
            self.depth -= 1
            return node
        return self.atom()

    def atom(self) -> Node:
        tok = self.peek()
        if tok is not None and tok.kind == "lparen":
            self.take()
            self.nest()
            node = self.or_expr()
            self.depth -= 1
            closing = self.peek()
            if closing is None or closing.kind != "rparen":
                raise self.fail("')'")
            self.take()
            return node
        if self.keyword("always"):
            self.take()
            return Always()
        return self.test()

    def operand(self, *, bare_is_literal: bool) -> Operand:
        tok = self.peek()
        if tok is None:
            raise self.fail("a value")
        if tok.kind == "string":
            self.take()
            return Literal(tok.text[1:-1])
        if tok.kind == "number":
            self.take()
            return Literal(float(tok.text) if "." in tok.text else int(tok.text))
        if tok.kind == "keyword" and tok.text in ("true", "false", "null"):
            self.take()
            return Literal({"true": True, "false": False, "null": None}[tok.text])
        if tok.kind == "word":
            self.take()
            return Literal(tok.text) if bare_is_literal else Path(tok.text)
        raise self.fail("a path or a value")

    def test(self) -> Node:
        left = self.operand(bare_is_literal=False)
        tok = self.peek()
        if tok is not None and tok.kind == "op":
            self.take()
            return Compare(tok.text, left, self.operand(bare_is_literal=False))
        if self.keyword("equals"):
            self.take()
            return Compare("==", left, self.operand(bare_is_literal=True))
        if self.keyword("contains"):
            self.take()
            return Contains(left, self.operand(bare_is_literal=True))
        if self.keyword("is"):
            self.take()
            negate = False
            if self.keyword("not"):
                self.take()
                negate = True
            if not self.keyword("empty"):
                raise self.fail("'empty' after 'is'")
            self.take()
            return Empty(left, negate)
        return Truthy(left)


def parse_when(text: str) -> Node:
    """Parse a ``when`` condition into its tree, or raise :class:`WhenSyntaxError`."""
    if not isinstance(text, str):
        raise WhenSyntaxError("a condition is text")
    if len(text) > MAX_WHEN_LENGTH:
        raise WhenSyntaxError(f"the condition is longer than {MAX_WHEN_LENGTH} characters")
    return _Parser(text).parse()


def when_paths(node: Node) -> list[str]:
    """Every path a condition reads, in order of appearance (duplicates kept once)."""
    seen: list[str] = []

    def visit_operand(operand: Operand) -> None:
        if isinstance(operand, Path) and operand.dotted not in seen:
            seen.append(operand.dotted)

    def visit(n: Node) -> None:
        if isinstance(n, Truthy | Empty):
            visit_operand(n.operand)
        elif isinstance(n, Compare | Contains):
            visit_operand(n.left)
            visit_operand(n.right)
        elif isinstance(n, Not):
            visit(n.operand)
        elif isinstance(n, AllOf | AnyOf):
            for part in n.operands:
                visit(part)

    visit(node)
    return seen


# ── withheld values ──────────────────────────────────────────────────────────


class Unavailable:
    """A value the run once had and cannot see now (see :data:`UNAVAILABLE`).

    One instance, :data:`UNAVAILABLE`; copies are the same instance. Test for it with
    :func:`is_withheld`, which also recognizes the trace's digest objects.
    """

    _instance: Unavailable | None = None

    def __new__(cls) -> Unavailable:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __copy__(self) -> Unavailable:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> Unavailable:
        return self

    def __reduce__(self) -> str:
        return "UNAVAILABLE"

    def __repr__(self) -> str:
        return "UNAVAILABLE"


#: Stands in for a step output the run cannot see: a condition that reads it is unknown.
UNAVAILABLE = Unavailable()


def is_digest(value: Any) -> bool:
    """Whether ``value`` is a trace digest in place of a body (the gateway's ``_digest``).

    ``{"redacted": true, "sha256": "<hex>", "bytes": <n>}``: read as a digest whenever
    ``redacted`` is ``true`` and ``sha256`` is text, so a digest that grows a field still
    reads as one.
    """
    return (
        isinstance(value, Mapping)
        and value.get("redacted") is True
        and isinstance(value.get("sha256"), str)
    )


def is_withheld(value: Any) -> bool:
    """Whether ``value`` is :data:`UNAVAILABLE` or a trace digest: not data to decide on."""
    return isinstance(value, Unavailable) or is_digest(value)


def _holds_withheld(value: Any, depth: int = 0) -> bool:
    if is_withheld(value):
        return True
    if depth >= _MAX_VALUE_DEPTH:
        return True  # too deep to look through: not known to be whole
    if isinstance(value, Mapping):
        return any(_holds_withheld(v, depth + 1) for v in value.values())
    if isinstance(value, list | tuple | set | frozenset):
        return any(_holds_withheld(v, depth + 1) for v in value)
    return False


def _reads_withheld(context: Mapping[str, Any], dotted: str) -> bool:
    """Whether ``dotted`` resolves to, passes through, or holds a withheld value."""
    current: Any = context
    for part in dotted.split("."):
        if is_withheld(current):
            return True
        if isinstance(current, Mapping):
            if part not in current:
                return False
            current = current[part]
        elif isinstance(current, Sequence) and not isinstance(current, str) and part.isdigit():
            index = int(part)
            if index >= len(current):
                return False
            current = current[index]
        else:
            return False
    return _holds_withheld(current)


# ── typed values ─────────────────────────────────────────────────────────────


class Money(Mapping[str, Any]):
    """An amount of money in one currency: a money field's value, as a condition reads it.

    A read-only mapping of ``amount`` and ``currency``, so ``<path>.amount`` and
    ``<path>.currency`` resolve, and it equals the plain ``{"amount", "currency"}`` value it
    stands for. Comparisons read the amount (see the module's *Typed values*).
    """

    __slots__ = ("_amount", "_currency")

    def __init__(self, amount: float, currency: str) -> None:
        self._amount = amount
        self._currency = currency

    @property
    def amount(self) -> float:
        return self._amount

    @property
    def currency(self) -> str:
        return self._currency

    def __getitem__(self, key: str) -> Any:
        if key == "amount":
            return self._amount
        if key == "currency":
            return self._currency
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(("amount", "currency"))

    def __len__(self) -> int:
        return 2

    def __repr__(self) -> str:
        return f"Money({self._amount!r}, {self._currency!r})"


class Day(str):
    """A date field's value (``YYYY-MM-DD``), as a condition reads it: ordered as a date."""

    __slots__ = ()


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ORDERING = frozenset({">", "<", ">=", "<="})


class _UndecidableError(Exception):
    """A comparison that cannot be told true or false: two currencies, ordered."""


def _as_date(value: Any) -> date | None:
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _typed(op: str, left: Any, right: Any) -> tuple[Any, Any]:
    """The two sides of a comparison as their types compare them (see *Typed values*)."""
    if isinstance(left, Money) and isinstance(right, Money):
        if left.currency == right.currency:
            return left.amount, right.amount
        if op in _ORDERING:
            raise _UndecidableError
        return left, right  # never equal: they differ in currency
    if isinstance(left, Money) and _number(right):
        return left.amount, right
    if isinstance(right, Money) and _number(left):
        return left, right.amount
    if isinstance(left, Day) or isinstance(right, Day):
        left_day, right_day = _as_date(left), _as_date(right)
        if left_day is not None and right_day is not None:
            return left_day, right_day
        if op in _ORDERING:
            return None, None  # a date orders only against a date
    return left, right


# ── evaluation ───────────────────────────────────────────────────────────────


def _resolve(context: Mapping[str, Any], dotted: str) -> Any:
    current: Any = context
    for part in dotted.split("."):
        if isinstance(current, Mapping):
            if part not in current:
                return None
            current = current[part]
        elif isinstance(current, Sequence) and not isinstance(current, str) and part.isdigit():
            index = int(part)
            if index >= len(current):
                return None
            current = current[index]
        else:
            return None
    return current


def _value(context: Mapping[str, Any], operand: Operand) -> Any:
    if isinstance(operand, Path):
        return _resolve(context, operand.dotted)
    return operand.value


def _compare(op: str, left: Any, right: Any) -> bool:
    left, right = _typed(op, left, right)
    if op == "==":
        return bool(left == right)
    if op == "!=":
        return bool(left != right)
    if left is None or right is None or isinstance(left, bool) or isinstance(right, bool):
        return False
    try:
        if op == ">":
            return bool(left > right)
        if op == "<":
            return bool(left < right)
        if op == ">=":
            return bool(left >= right)
        return bool(left <= right)
    except TypeError:
        return False


def _contains(container: Any, item: Any) -> bool:
    if isinstance(container, str):
        return isinstance(item, str) and item in container
    if isinstance(container, Mapping):
        return item in container
    if isinstance(container, Sequence | set | frozenset):
        return item in container
    return False


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str | Mapping | Sequence | set | frozenset):
        return len(value) == 0
    return False


def _eval(node: Node, context: Mapping[str, Any]) -> bool:
    if isinstance(node, Always):
        return True
    if isinstance(node, Truthy):
        return bool(_value(context, node.operand))
    if isinstance(node, Compare):
        return _compare(node.op, _value(context, node.left), _value(context, node.right))
    if isinstance(node, Contains):
        return _contains(_value(context, node.left), _value(context, node.right))
    if isinstance(node, Empty):
        return _is_empty(_value(context, node.operand)) != node.negate
    if isinstance(node, Not):
        return not _eval(node.operand, context)
    # Every part is evaluated, so an undecidable one is found whatever the others say.
    results = [_eval(part, context) for part in node.operands]
    return all(results) if isinstance(node, AllOf) else any(results)


def when_verdict(condition: str | Node, context: Mapping[str, Any]) -> str:
    """:data:`TRUE`, :data:`FALSE` or :data:`UNKNOWN`: whether ``condition`` holds.

    :data:`UNKNOWN` when any path the condition reads resolves to a withheld value
    (:func:`is_withheld`), passes through one, or holds one -- whatever the rest of the
    condition says: an answer that rests on part of it would still be a guess about what
    the withheld value was. :data:`UNKNOWN` too when the condition orders two amounts of
    money in different currencies, wherever in the condition it does so. Never raises: a
    condition that does not parse is false.
    """
    try:
        node = parse_when(condition) if isinstance(condition, str) else condition
        if any(_reads_withheld(context, path) for path in when_paths(node)):
            return UNKNOWN
        return TRUE if _eval(node, context) else FALSE
    except _UndecidableError:
        return UNKNOWN
    except (WhenSyntaxError, RecursionError):
        return FALSE


def evaluate_when(condition: str | Node, context: Mapping[str, Any]) -> bool:
    """Whether ``condition`` holds against ``context``. Never raises: bad input is false.

    A condition :func:`when_verdict` calls :data:`UNKNOWN` does not hold here; a caller
    that must tell "false" from "cannot tell" asks :func:`when_verdict`.
    """
    return when_verdict(condition, context) == TRUE


__all__ = [
    "FALSE",
    "MAX_WHEN_DEPTH",
    "MAX_WHEN_LENGTH",
    "TRUE",
    "UNAVAILABLE",
    "UNKNOWN",
    "Day",
    "Money",
    "Node",
    "Unavailable",
    "WhenSyntaxError",
    "evaluate_when",
    "is_digest",
    "is_withheld",
    "parse_when",
    "when_paths",
    "when_verdict",
]
