"""Planner, Writer, and Checker agents (no hardcoded reputations)."""

from dataclasses import dataclass
from fractions import Fraction
import re
from typing import Any

from ed25519_util import generate_keypair
from hub import Hub


# ---------------------------------------------------------------------------
# Safe independent linear equation solver (no eval, exact Fraction arithmetic)
# Represents any linear expression as (a, b) meaning a*x + b.
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?|x|[()+\-*/]")


class _LinearExpr:
    def __init__(self, coeff: Fraction = Fraction(0), const: Fraction = Fraction(0)) -> None:
        self.coeff = coeff
        self.const = const

    def __add__(self, other: "_LinearExpr") -> "_LinearExpr":
        return _LinearExpr(self.coeff + other.coeff, self.const + other.const)

    def __sub__(self, other: "_LinearExpr") -> "_LinearExpr":
        return _LinearExpr(self.coeff - other.coeff, self.const - other.const)

    def __neg__(self) -> "_LinearExpr":
        return _LinearExpr(-self.coeff, -self.const)

    def __mul__(self, other: "_LinearExpr") -> "_LinearExpr":
        if self.coeff != 0 and other.coeff != 0:
            raise ValueError("Non-linear term (x * x) is not supported.")
        return _LinearExpr(
            self.coeff * other.const + other.coeff * self.const,
            self.const * other.const,
        )

    def __truediv__(self, other: "_LinearExpr") -> "_LinearExpr":
        if other.coeff != 0 or other.const == 0:
            raise ValueError("Only division by a non-zero constant is supported.")
        return _LinearExpr(self.coeff / other.const, self.const / other.const)

    def evaluate(self, x: Fraction) -> Fraction:
        return self.coeff * x + self.const


def _tokenize_with_implicit_mul(expr: str) -> list[str]:
    compact = expr.replace(" ", "")
    raw = _TOKEN_RE.findall(compact)
    if "".join(raw) != compact:
        raise ValueError(f"Unsupported character in expression: {expr!r}")

    tokens: list[str] = []
    for tok in raw:
        if tokens:
            prev = tokens[-1]
            prev_is_value = prev not in "(+-*/"
            cur_starts_value = tok not in ")+-*/"
            if prev_is_value and cur_starts_value:
                tokens.append("*")
        tokens.append(tok)
    return tokens


class _Parser:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self) -> str:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse_expr(self) -> _LinearExpr:
        node = self.parse_term()
        while self.peek() in ("+", "-"):
            op = self.consume()
            right = self.parse_term()
            node = node + right if op == "+" else node - right
        return node

    def parse_term(self) -> _LinearExpr:
        node = self.parse_unary()
        while self.peek() in ("*", "/"):
            op = self.consume()
            right = self.parse_unary()
            node = node * right if op == "*" else node / right
        return node

    def parse_unary(self) -> _LinearExpr:
        if self.peek() == "+":
            self.consume()
            return self.parse_unary()
        if self.peek() == "-":
            self.consume()
            return -self.parse_unary()
        return self.parse_primary()

    def parse_primary(self) -> _LinearExpr:
        tok = self.peek()
        if tok is None:
            raise ValueError("Unexpected end of expression.")
        if tok == "(":
            self.consume()
            node = self.parse_expr()
            if self.consume() != ")":
                raise ValueError("Mismatched parentheses.")
            return node
        if tok == "x":
            self.consume()
            return _LinearExpr(Fraction(1), Fraction(0))
        self.consume()
        return _LinearExpr(Fraction(0), Fraction(tok))


def solve_linear_equation(equation: str) -> tuple[Fraction, Fraction, Fraction]:
    """Independently solve a linear equation in x.

    Returns (x_solution, lhs_value_at_x, rhs_value_at_x).
    """
    parts = equation.split("=")
    if len(parts) != 2:
        raise ValueError(f"Equation must contain exactly one '=': {equation!r}")

    lhs_parser = _Parser(_tokenize_with_implicit_mul(parts[0]))
    rhs_parser = _Parser(_tokenize_with_implicit_mul(parts[1]))
    lhs = lhs_parser.parse_expr()
    rhs = rhs_parser.parse_expr()
    if lhs_parser.peek() is not None or rhs_parser.peek() is not None:
        raise ValueError(f"Could not parse full equation: {equation!r}")

    coeff = lhs.coeff - rhs.coeff
    const = rhs.const - lhs.const
    if coeff == 0:
        raise ValueError(f"Equation has no unique solution: {equation!r}")

    solution = const / coeff
    return solution, lhs.evaluate(solution), rhs.evaluate(solution)


def format_fraction(val: Fraction) -> str:
    return str(val.numerator) if val.denominator == 1 else f"{val.numerator}/{val.denominator}"


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------


@dataclass
class AgentIdentity:
    name: str
    owner: str
    skills: list[str]
    permissions: list[str]
    private_key: str
    public_key: str


class BaseAgent:
    def __init__(
        self,
        hub: Hub,
        name: str,
        owner: str,
        skills: list[str],
        permissions: list[str],
        registration_reason: str,
        replace: bool = False,
    ) -> None:
        self.hub = hub
        private_key, public_key = generate_keypair()
        self.identity = AgentIdentity(
            name=name,
            owner=owner,
            skills=skills,
            permissions=permissions,
            private_key=private_key,
            public_key=public_key,
        )
        self.hub.register_agent(
            name=name,
            owner=owner,
            skills=skills,
            permissions=permissions,
            public_key=public_key,
            reason=registration_reason,
            replace=replace,
        )

    def send(
        self,
        recipient: str,
        msg_type: str,
        payload: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        envelope = self.hub.build_signed_message(
            sender=self.identity.name,
            recipient=recipient,
            msg_type=msg_type,
            payload=payload,
            private_key_hex=self.identity.private_key,
        )
        self.hub.deliver_message(envelope, reason=reason)
        return envelope


class WriterAgent(BaseAgent):
    def draft_worksheet(self, topic: str, num_questions: int) -> dict[str, Any]:
        bank = [
            {
                "id": 1,
                "difficulty": "Easy",
                "prompt": "Solve for x.",
                "equation": "x + 9 = 17",
                "proposed_answer": "8",
            },
            {
                "id": 2,
                "difficulty": "Easy",
                "prompt": "Solve for x.",
                "equation": "4x - 7 = 21",
                "proposed_answer": "7",
            },
            {
                "id": 3,
                "difficulty": "Easy",
                "prompt": "Solve for x.",
                "equation": "7 - 2x = 1",
                "proposed_answer": "3",
            },
            {
                "id": 4,
                "difficulty": "Medium",
                "prompt": "Collect x terms on one side and solve.",
                "equation": "5x + 3 = 2x + 18",
                "proposed_answer": "5",
            },
            {
                "id": 5,
                "difficulty": "Medium",
                "prompt": "Expand the bracket and solve for x.",
                "equation": "3(x - 4) = 15",
                "proposed_answer": "9",
            },
            {
                "id": 6,
                "difficulty": "Medium",
                "prompt": "Clear the denominator and solve for x.",
                "equation": "(x + 6)/3 = 5",
                "proposed_answer": "9",
            },
            {
                "id": 7,
                "difficulty": "Challenge",
                "prompt": "Expand both sides and solve for x.",
                "equation": "2(3x + 5) = 4(x + 6)",
                "proposed_answer": "7",
            },
            {
                "id": 8,
                "difficulty": "Challenge",
                "prompt": "Use the LCM of the denominators to solve for x.",
                "equation": "x/2 + x/3 = 5",
                "proposed_answer": "6",
            },
        ]
        questions = bank[:num_questions]
        self.hub.log_action(
            actor=self.identity.name,
            action="draft_worksheet",
            reason=f"Created {len(questions)} progressive Class 8 questions on '{topic}'.",
            details={"question_ids": [q["id"] for q in questions]},
        )
        return {"topic": topic, "grade": "Class 8", "questions": questions}


class CheckerAgent(BaseAgent):
    def check_worksheet(self, worksheet: dict[str, Any]) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        all_passed = True

        for q in worksheet["questions"]:
            independent_x, lhs_val, rhs_val = solve_linear_equation(q["equation"])
            expected_str = format_fraction(independent_x)
            proposed = Fraction(q["proposed_answer"])
            balanced = lhs_val == rhs_val
            matches_writer = independent_x == proposed
            passed = balanced and matches_writer
            if not passed:
                all_passed = False

            results.append(
                {
                    "id": q["id"],
                    "equation": q["equation"],
                    "writer_answer": q["proposed_answer"],
                    "independent_answer": expected_str,
                    "lhs_check": format_fraction(lhs_val),
                    "rhs_check": format_fraction(rhs_val),
                    "passed": passed,
                }
            )
            self.hub.log_action(
                actor=self.identity.name,
                action="verify_question",
                reason=(
                    f"Independently solved Q{q['id']} ({q['equation']}) -> x = {expected_str}; "
                    f"substitution gives {lhs_val} == {rhs_val}; "
                    f"matches writer answer '{q['proposed_answer']}': {matches_writer}."
                ),
                details={"question_id": q["id"], "passed": passed},
            )

        return {
            "all_passed": all_passed,
            "checked_count": len(results),
            "results": results,
        }


class PlannerAgent(BaseAgent):
    def format_markdown(
        self,
        worksheet: dict[str, Any],
        report: dict[str, Any],
        writer_name: str,
        checker_name: str,
        writer_rep: float,
        checker_rep: float,
    ) -> str:
        lines = [
            "# Class 8 Worksheet: Linear Equations in One Variable",
            "",
            f"- **Planned by:** `{self.identity.name}`",
            f"- **Written by:** `{writer_name}` (reputation `{writer_rep:.4f}` from history)",
            f"- **Independently checked by:** `{checker_name}` (reputation `{checker_rep:.4f}` from history)",
            f"- **Verification status:** {'PASSED' if report['all_passed'] else 'NEEDS REVISION'} "
            f"({sum(1 for r in report['results'] if r['passed'])}/{report['checked_count']} correct)",
            "",
            "## Questions",
            "",
        ]
        for q in worksheet["questions"]:
            lines.append(
                f"{q['id']}. **[{q['difficulty']}]** {q['prompt']}  \n"
                f"   Equation: `{q['equation']}`"
            )
            lines.append("")

        lines.extend(
            [
                "## Independently Verified Answer Key",
                "",
                "| # | Equation | Writer Answer | Checker Solution | Check (LHS = RHS) | Status |",
                "|---|----------|---------------|------------------|-------------------|--------|",
            ]
        )
        for r in report["results"]:
            status = "PASS" if r["passed"] else "FAIL"
            lines.append(
                f"| {r['id']} | `{r['equation']}` | `{r['writer_answer']}` | "
                f"`x = {r['independent_answer']}` | `{r['lhs_check']} = {r['rhs_check']}` | {status} |"
            )
        lines.append("")
        return "\n".join(lines)
