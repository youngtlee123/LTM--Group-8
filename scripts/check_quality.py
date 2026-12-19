"""Kiểm tra chất lượng mã trong CI (chạy trước pytest).

Chặn những thứ pytest không bắt được:
  1. File .py rỗng hoặc chỉ có comment/docstring/pass (trừ __init__.py).
  2. File test không có hàm test nào.
  3. File 0 byte (trừ __init__.py, .gitkeep).
  4. File .py đặt ở gốc repo (chỉ cho phép main.py).
  5. Hai file .py có nội dung code giống hệt nhau.
  6. Khối code copy trùng (>= MIN_BLOCK dòng code liên tiếp giống nhau).
Khi có --base (chạy trong PR):
  7. File .py mới trùng tên với module đã có ở thư mục khác.
  8. Số test giảm so với nhánh gốc (main).
  9. Cảnh báo (không chặn) nếu PR sửa/xóa file do thành viên khác viết.

Cách chạy:
  python scripts/check_quality.py                    # kiểm tra toàn repo
  python scripts/check_quality.py --base origin/main # thêm kiểm tra so với main
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import os
import re
import subprocess
import sys
import tempfile
import tokenize
from collections import defaultdict
from pathlib import Path

MIN_BLOCK = 8  # số dòng code liên tiếp giống nhau thì tính là copy
ALLOWED_ROOT_PY = {"main.py"}
ALLOWED_EMPTY = {"__init__.py", ".gitkeep"}
SAME_NAME_OK = {"__init__.py", "__main__.py", "conftest.py"}

errors: list[str] = []
warnings: list[str] = []


def error(msg: str, path: str | None = None, line: int | None = None) -> None:
    loc = ""
    if path:
        loc = f" file={path}" + (f",line={line}" if line else "")
    print(f"::error{loc}::{msg}")
    errors.append(msg)


def warn(msg: str) -> None:
    print(f"::warning::{msg}")
    warnings.append(msg)


def git(*args: str, cwd: str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def tracked_files() -> list[str]:
    try:
        return [f for f in git("ls-files").splitlines() if f and os.path.isfile(f)]
    except (subprocess.CalledProcessError, FileNotFoundError):
        skip = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "certs"}
        out = []
        for root, dirs, files in os.walk("."):
            dirs[:] = [d for d in dirs if d not in skip]
            out += [os.path.relpath(os.path.join(root, f)).replace(os.sep, "/") for f in files]
        return out


# ---------- 1-3: file rỗng ----------

def is_docstring(node: ast.stmt) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def meaningful(body: list[ast.stmt]) -> list[ast.stmt]:
    return [n for n in body if not is_docstring(n) and not isinstance(n, ast.Pass)]


def check_empty(path: str, text: str) -> ast.Module | None:
    name = os.path.basename(path)
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError as exc:
        error(f"Lỗi cú pháp: {exc.msg}", path, exc.lineno)
        return None
    if name == "__init__.py":
        return tree
    if not meaningful(tree.body):
        error(f"File code rỗng (chỉ có comment/docstring/pass): {path}. Hãy thêm code thật hoặc xóa file.", path)
        return tree
    if path.startswith("tests/") and name.startswith("test_"):
        has_test = any(
            (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"))
            or (isinstance(n, ast.ClassDef) and n.name.startswith("Test"))
            for n in tree.body
        )
        if not has_test:
            error(f"File test không có hàm test_* nào: {path}", path)
    # hàm/lớp chỉ có "pass" hoặc "..." (khung chưa viết)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = [n for n in node.body if not is_docstring(n)]
            if body and all(isinstance(n, ast.Pass) for n in body):
                error(f"Hàm '{node.name}' chưa có code (chỉ có pass)", path, node.lineno)
    return tree


# ---------- 5-6: code trùng ----------

TRIVIAL = re.compile(r"^(\)|\]|\}|\),|\],|\},|else:|try:|finally:|return|pass|continue|break|\.\.\.)$")


def code_lines(text: str) -> list[tuple[int, str]]:
    """Các dòng code đã chuẩn hóa: bỏ comment, docstring, dòng trống, import, dòng tầm thường."""
    doc_lines: set[int] = set()
    try:
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.body and is_docstring(node.body[0]):
                    d = node.body[0]
                    doc_lines.update(range(d.lineno, (d.end_lineno or d.lineno) + 1))
    except SyntaxError:
        return []
    comment_cols: dict[int, int] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                comment_cols[tok.start[0]] = tok.start[1]
    except (tokenize.TokenError, IndentationError):
        pass
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        if i in doc_lines:
            continue
        line = raw[: comment_cols[i]] if i in comment_cols else raw
        line = " ".join(line.split())
        if not line or line.startswith(("import ", "from ")) or TRIVIAL.match(line):
            continue
        out.append((i, line))
    return out


def check_duplicates(sources: dict[str, str]) -> None:
    normalized = {p: code_lines(t) for p, t in sources.items()}

    # 5. file trùng nội dung
    by_hash: dict[str, list[str]] = defaultdict(list)
    for p, lines in normalized.items():
        if os.path.basename(p) == "__init__.py" or len(lines) < 3:
            continue
        h = hashlib.sha1("\n".join(l for _, l in lines).encode()).hexdigest()
        by_hash[h].append(p)
    dup_files = set()
    for paths in by_hash.values():
        if len(paths) > 1:
            dup_files.update(paths)
            error("Các file có nội dung code giống hệt nhau: " + ", ".join(sorted(paths)), sorted(paths)[-1])

    # 6. khối code copy trùng
    seen: dict[str, tuple[str, int]] = {}
    reported: set[tuple[str, str]] = set()
    last_hit: dict[tuple[str, str], int] = {}
    for p in sorted(normalized):
        if p in dup_files:
            continue
        lines = normalized[p]
        for k in range(len(lines) - MIN_BLOCK + 1):
            window = lines[k : k + MIN_BLOCK]
            key = hashlib.sha1("\n".join(l for _, l in window).encode()).hexdigest()
            here = (p, window[0][0])
            if key not in seen:
                seen[key] = here
                continue
            other = seen[key]
            if other[0] == p and abs(other[1] - here[1]) < MIN_BLOCK * 2:
                continue  # chồng lên chính nó
            pair = (other[0], p)
            if pair in reported and here[1] - last_hit[pair] <= MIN_BLOCK * 2:
                last_hit[pair] = here[1]
                continue  # cùng một khối dài, đã báo
            reported.add(pair)
            last_hit[pair] = here[1]
            error(
                f"Khối code >= {MIN_BLOCK} dòng bị copy trùng: {p}:{here[1]} giống {other[0]}:{other[1]}. "
                "Hãy tách thành hàm dùng chung thay vì copy.",
                p, here[1],
            )


# ---------- 7-9: so với main ----------

def count_tests(cwd: str) -> int | None:
    if not os.path.isdir(os.path.join(cwd, "tests")):
        return 0
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=cwd, capture_output=True, text=True,
    )
    if r.returncode == 5:
        return 0
    if r.returncode != 0:
        return None
    return sum(1 for line in r.stdout.splitlines() if "::" in line)


def check_against_base(base: str, files: list[str]) -> None:
    try:
        merge_base = git("merge-base", base, "HEAD").strip()
        diff = git("diff", "--name-status", merge_base, "HEAD").splitlines()
    except subprocess.CalledProcessError as exc:
        warn(f"Không so được với {base} ({exc.stderr.strip()}); bỏ qua kiểm tra so với main.")
        return
    added, changed = [], []
    for row in diff:
        parts = row.split("\t")
        status, path = parts[0], parts[-1]
        changed.append(path)
        if status.startswith(("A", "R", "C")):
            added.append(path)

    # 7. file mới trùng tên module đã có
    existing = defaultdict(list)
    for f in files:
        if f.endswith(".py") and f not in added:
            existing[os.path.basename(f)].append(f)
    for f in added:
        name = os.path.basename(f)
        if f.endswith(".py") and name not in SAME_NAME_OK and existing.get(name):
            error(f"File mới {f} trùng tên với {', '.join(existing[name])}: có thể làm trùng việc đã có. "
                  "Sửa file sẵn có hoặc đặt tên khác.", f)

    # 8. số test không được giảm
    head_n = count_tests(".")
    with tempfile.TemporaryDirectory() as tmp:
        wt = os.path.join(tmp, "base")
        try:
            git("worktree", "add", "--detach", wt, merge_base)
            base_n = count_tests(wt)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", wt], capture_output=True)
    print(f"Số test: {base} = {base_n}, PR = {head_n}")
    if head_n is None:
        error("pytest không thu thập được test của PR (lỗi import?). Xem bước Run tests.")
    elif base_n is not None and head_n < base_n:
        error(f"Số test giảm từ {base_n} xuống {head_n}. Không được xóa test của người khác.")

    # 9. PR sửa/xóa file người khác viết (chỉ cảnh báo, để người duyệt xem có trùng việc không)
    try:
        pr_authors = set(git("log", "--no-merges", "--format=%ae", f"{merge_base}..HEAD").split())
    except subprocess.CalledProcessError:
        pr_authors = set()
    touched_others = []
    for row in diff:
        parts = row.split("\t")
        if not parts[0].startswith(("M", "D")):
            continue
        path = parts[1]
        try:
            owners = set(git("log", "--no-merges", "--format=%ae", merge_base, "--", path).split())
        except subprocess.CalledProcessError:
            continue
        if pr_authors and owners and not owners & pr_authors:
            touched_others.append(path)
    if touched_others:
        warn("PR sửa/xóa file do thành viên khác viết: " + ", ".join(touched_others) +
             ". Người duyệt kiểm tra có làm trùng hoặc ghi đè việc của người khác không.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", help="nhánh gốc để so sánh, ví dụ origin/main")
    args = ap.parse_args()

    files = tracked_files()
    sources: dict[str, str] = {}
    for f in files:
        name = os.path.basename(f)
        if f.endswith(".py") and "/" not in f and f not in ALLOWED_ROOT_PY:
            error(f"File {f} nằm ở gốc repo. Chỉ main.py được ở gốc; code đặt vào đúng thư mục "
                  "(common/, target/, client/, loadfuzz/, dashboard/, tests/).", f)
        if os.path.getsize(f) == 0 and name not in ALLOWED_EMPTY:
            error(f"File rỗng 0 byte: {f}", f)
            continue
        if f.endswith(".py"):
            text = Path(f).read_text(encoding="utf-8", errors="replace")
            if check_empty(f, text) is not None:
                sources[f] = text

    check_duplicates(sources)
    if args.base:
        check_against_base(args.base, files)

    print(f"Đã kiểm tra {len(sources)} file .py: {len(errors)} lỗi, {len(warnings)} cảnh báo.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
