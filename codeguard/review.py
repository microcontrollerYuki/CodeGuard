import re
from pathlib import Path

from .analyzer import analyze
from .model import Finding


# Preserve quoted literals so // and /* inside strings do not start comments.
_C_COMMENTS = re.compile(r'''("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*[\s\S]*?\*/''')
_DIRECTIVE = re.compile(r"^#\s*([a-z]+)\b\s*(.*)$")


def _has_include_guard(data: bytes) -> bool:
    # Guard directives are ASCII, including in Keil projects using GBK.
    source = data.removeprefix(b"\xef\xbb\xbf").decode("latin-1")
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    source = source.replace("\\\n", "")
    source = _C_COMMENTS.sub(lambda match: match[1] or " " + "\n" * match[0].count("\n"), source)
    lines = [line.strip() for line in source.split("\n") if line.strip()]
    depth = 0
    guard = None
    for index, line in enumerate(lines):
        directive = _DIRECTIVE.fullmatch(line)
        if not directive:
            continue
        kind, value = directive.groups()
        if kind == "pragma" and value == "once" and depth == 0:
            return True
        if kind in ("if", "ifdef", "ifndef"):
            if index == 0 and kind == "ifndef" and re.fullmatch(r"[A-Za-z_]\w*", value):
                guard = value
            depth += 1
        elif kind in ("else", "elif") and depth == 1:
            guard = None
        elif kind == "endif":
            depth -= 1
            if depth == 0 and index < len(lines) - 1:
                guard = None
    if guard is None or depth != 0 or len(lines) < 3:
        return False
    define = _DIRECTIVE.fullmatch(lines[1])
    return bool(define and define[1] == "define" and define[2].split(maxsplit=1)[:1] == [guard])


def run_review(root: Path, selected: set[str], target, progress=None) -> list[Finding]:
    if not selected:
        raise ValueError("请至少勾选一个源文件或头文件。")
    findings = []
    readable = set()
    if progress:
        progress("正在读取审查文件…")
    for relative in sorted(selected):
        path = root / relative
        try:
            with path.open("rb") as stream:
                if path.suffix.lower() == ".h" and not _has_include_guard(stream.read()):
                    findings.append(Finding(relative, 1, "提醒", "头文件保护", "",
                                            "请添加匹配的头文件保护宏或 #pragma once。"))
            readable.add(relative)
        except OSError as exc:
            findings.append(Finding(relative, 1, "未完成", "文件读取", "", str(exc)))
    if readable:
        findings.extend(analyze(root, readable, target, progress))
    return sorted(set(findings), key=lambda item: (
        item.path.casefold(), item.line, item.level, item.rule, item.name, item.message
    ))
