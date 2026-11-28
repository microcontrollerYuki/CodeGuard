import csv
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    level: str
    rule: str
    name: str
    message: str


def status(findings: list[Finding]) -> str:
    levels = {item.level for item in findings}
    if "未完成" in levels:
        return "审查不完整"
    return "不通过" if "错误" in levels else "通过"


def export_csv(path: Path, findings: list[Finding]) -> None:
    path = Path(path)
    staged = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False,
                                encoding="utf-8-sig", newline="") as stream:
            staged = Path(stream.name)
            writer = csv.writer(stream)
            writer.writerow(("文件", "行号", "级别", "规则", "名称", "说明"))
            for item in findings:
                writer.writerow((item.path, item.line, item.level, item.rule, item.name, item.message))
        os.replace(staged, path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
