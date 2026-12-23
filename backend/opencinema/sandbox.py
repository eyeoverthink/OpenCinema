"""
Security Sandboxes for OpenCinema v0.1:
1. PathSandbox: strict workspace jail preventing path traversal, symlink escapes,
   arbitrary filesystem access, and disallowed file extensions.
2. CodeSandbox: AST-restricted Python procedural math evaluator forbidding imports,
   dunder access, filesystem/OS calls, classes, and unsafe constructs.
"""

from __future__ import annotations

import ast
import math
from pathlib import Path, PureWindowsPath
from typing import Any, Iterable


class SandboxViolationError(ValueError):
    """Raised when a path or code expression attempts to escape the sandbox."""


class PathSandbox:
    def __init__(self, roots: dict[str, Path]):
        self.roots: dict[str, Path] = {}
        for name, root in roots.items():
            resolved = Path(root).resolve()
            resolved.mkdir(parents=True, exist_ok=True)
            self.roots[name] = resolved

    def resolve(
        self,
        rel_or_abs: str | Path,
        root_name: str = "data",
        must_exist: bool = False,
        allowed_exts: Iterable[str] | None = None,
    ) -> Path:
        if root_name not in self.roots:
            raise SandboxViolationError(f"Unknown sandbox root: {root_name}")
        root = self.roots[root_name]
        raw = str(rel_or_abs or "").strip()
        if not raw or "\x00" in raw:
            raise SandboxViolationError("Invalid empty or null-byte path.")

        candidate = Path(raw)
        windows_path = PureWindowsPath(raw)
        # Refuse drive-relative / foreign-platform anchored paths rather than
        # treating e.g. C:/Windows/... as a harmless Linux-relative filename.
        # Native absolute paths still undergo the same root containment check.
        if not candidate.is_absolute() and (windows_path.drive or windows_path.root):
            raise SandboxViolationError("Non-native or drive-relative anchored path blocked.")
        if "\\" in raw and ".." in windows_path.parts:
            raise SandboxViolationError("Windows traversal component blocked.")
        if candidate.is_absolute():
            target = candidate.resolve()
        else:
            target = (root / candidate).resolve()

        try:
            target.relative_to(root)
        except ValueError as exc:
            raise SandboxViolationError(
                f"Path escape blocked: '{raw}' resolves outside sandbox root '{root_name}'."
            ) from exc

        if allowed_exts is not None:
            exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in allowed_exts}
            if target.suffix.lower() not in exts:
                raise SandboxViolationError(
                    f"Disallowed file extension '{target.suffix}'. Allowed: {sorted(exts)}"
                )

        if must_exist and not target.exists():
            raise FileNotFoundError(f"Sandboxed file not found: {target.name}")

        return target


# ── AST-Restricted Procedural Math Sandbox ────────────────────────────────────

def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _lerp(a: float, b: float, t: float) -> float:
    return float(a) + (float(b) - float(a)) * float(t)


def _vec3(x: float, y: float, z: float) -> list[float]:
    return [float(x), float(y), float(z)]


SAFE_MATH_FUNCS: dict[str, Any] = {
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "sqrt": math.sqrt,
    "pow": pow,
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "exp": math.exp,
    "log": math.log,
    "pi": math.pi,
    "tau": math.tau,
    "e": math.e,
    "clamp": _clamp,
    "lerp": _lerp,
    "vec3": _vec3,
}

FORBIDDEN_NODES = (
    ast.Import,
    ast.ImportFrom,
    ast.Global,
    ast.Nonlocal,
    ast.Delete,
    ast.With,
    ast.AsyncWith,
    ast.Raise,
    ast.Try,
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Await,
    ast.Lambda,
    ast.Yield,
    ast.YieldFrom,
)

ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.BoolOp,
    ast.Compare,
    ast.IfExp,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.UAdd,
    ast.USub,
    ast.Not,
    ast.And,
    ast.Or,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
)

MAX_AST_NODES = 200
MAX_INT_BITS = 4096  # about 1,233 digits: far beyond any curve or offset, far below a memory blow-up
MAX_EXPONENT = 100


def _safe_pow(base: Any, exp: Any) -> Any:
    """`**` and pow(): v0.1 capped only literal exponents, so 9**9**9 or pow(9, 10**9) ran forever."""
    if isinstance(base, bool) or isinstance(exp, bool) or not isinstance(base, (int, float)) or not isinstance(exp, (int, float)):
        raise SandboxViolationError("Powers take numbers only.")
    if abs(exp) > MAX_EXPONENT:
        raise SandboxViolationError(f"Exponent magnitude capped at {MAX_EXPONENT}.")
    if isinstance(base, int) and isinstance(exp, int):
        if exp >= 0 and base.bit_length() * exp > MAX_INT_BITS:
            raise SandboxViolationError("Result too large.")
        return base**exp
    try:
        return math.pow(float(base), float(exp))
    except (OverflowError, ValueError) as exc:
        raise SandboxViolationError(f"Math error: {exc}") from exc


def _safe_mul(a: Any, b: Any) -> Any:
    """`*` on numbers only: v0.1 let [0]*999999999 or 'a'*999999999 eat all memory."""
    for v in (a, b):
        if not isinstance(v, (int, float)):
            raise SandboxViolationError("Multiplication takes numbers only.")
    if isinstance(a, int) and isinstance(b, int) and a.bit_length() + b.bit_length() > MAX_INT_BITS:
        raise SandboxViolationError("Result too large.")
    return a * b


SAFE_MATH_FUNCS["pow"] = _safe_pow


class _GuardOps(ast.NodeTransformer):
    """After validation: route every ** and * through the guarded functions above."""

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        guard = {ast.Pow: "_oc_pow", ast.Mult: "_oc_mul"}.get(type(node.op))
        if guard is None:
            return node
        return ast.copy_location(ast.Call(func=ast.Name(id=guard, ctx=ast.Load()), args=[node.left, node.right], keywords=[]), node)


class CodeSandbox:
    """Safe procedural expression evaluator for animation curves, physics & offsets."""

    @staticmethod
    def validate_code(expr: str) -> ast.Expression:
        src = str(expr or "").strip()
        if not src:
            raise SandboxViolationError("Empty expression.")
        if len(src) > 1000:
            raise SandboxViolationError("Expression exceeds maximum length (1000 chars).")
        if "__" in src:
            raise SandboxViolationError("Dunder identifier access ('__') is forbidden.")

        try:
            tree = ast.parse(src, mode="eval")
        except SyntaxError as exc:
            raise SandboxViolationError(f"Syntax error in expression: {exc}") from exc

        node_count = 0
        for node in ast.walk(tree):
            node_count += 1
            if node_count > MAX_AST_NODES:
                raise SandboxViolationError(f"Expression exceeds AST complexity limit ({MAX_AST_NODES} nodes).")
            if isinstance(node, FORBIDDEN_NODES):
                raise SandboxViolationError(f"Forbidden construct: {type(node).__name__}")
            if isinstance(node, ast.Attribute):
                raise SandboxViolationError("Attribute access is forbidden inside the math sandbox.")
            if not isinstance(node, ALLOWED_NODES):
                raise SandboxViolationError(f"Disallowed AST node: {type(node).__name__}")
            if isinstance(node, ast.Constant) and (
                isinstance(node.value, bool) is False and not isinstance(node.value, (int, float))
            ):
                raise SandboxViolationError("Only numeric constants are allowed.")
            if isinstance(node, ast.Name):
                if node.id.startswith("_"):
                    raise SandboxViolationError(f"Private identifier '{node.id}' is forbidden.")
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name):
                    raise SandboxViolationError("Only direct calls to allow-listed math functions are permitted.")
                if node.func.id not in SAFE_MATH_FUNCS or not callable(SAFE_MATH_FUNCS[node.func.id]):
                    raise SandboxViolationError(f"Function '{node.func.id}' is not allow-listed.")
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
                if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)):
                    if abs(node.right.value) > 100:
                        raise SandboxViolationError("Exponent magnitude capped at 100.")
        return tree

    @classmethod
    def eval_expression(cls, expr: str, context: dict[str, Any] | None = None) -> Any:
        tree = cls.validate_code(expr)
        env: dict[str, Any] = dict(SAFE_MATH_FUNCS)
        if context:
            for k, v in context.items():
                if not str(k).startswith("_") and isinstance(v, (int, float, bool)):
                    env[str(k)] = v
        env["_oc_pow"] = _safe_pow
        env["_oc_mul"] = _safe_mul
        guarded = ast.fix_missing_locations(_GuardOps().visit(tree))
        # Execute compiled AST with zero builtins
        code_obj = compile(guarded, "<opencinema-sandbox>", "eval")
        try:
            value = eval(code_obj, {"__builtins__": {}}, env)
        except SandboxViolationError:
            raise
        except (ArithmeticError, ValueError, TypeError) as exc:
            raise SandboxViolationError(f"Math error: {exc}") from exc
        if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > MAX_INT_BITS:
            raise SandboxViolationError("Result too large.")
        return value
