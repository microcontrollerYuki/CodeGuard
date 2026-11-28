"""Windows project discovery, Keil target settings and remembered selections."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
from shutil import which
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET


def _files(root: Path, suffixes: set[str]) -> list[Path]:
    def on_error(error: OSError) -> None:
        raise error

    result = []
    for base, dirs, names in os.walk(root, onerror=on_error):
        # A Windows junction can point back into this tree or outside the project.
        dirs[:] = [name for name in dirs if not (Path(base) / name).is_junction()]
        for name in names:
            if Path(name).suffix.lower() in suffixes:
                result.append(Path(base) / name)
    return sorted(result, key=lambda path: path.as_posix().casefold())


def scan(root: Path) -> list[str]:
    return [path.relative_to(root).as_posix() for path in _files(root, {".c", ".h"})]


def _key(rel: str) -> str:
    path = PureWindowsPath(rel)
    if path.anchor or ".." in path.parts:
        raise ValueError(f"选择路径必须位于项目内：{rel}")
    return "/".join(path.parts).casefold()


class Selection:
    def __init__(self, root: Path):
        project_key = os.path.normcase(str(root.resolve()))
        digest = hashlib.sha256(project_key.encode("utf-8")).hexdigest()
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        self._file = local / "CodeGuard" / "selections" / f"{digest}.json"
        self._rules: dict[str, bool] = {}
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or any(type(x) is not bool for x in data.values()):
                raise ValueError("期望路径与布尔值组成的映射")
            self._rules = {_key(key): value for key, value in data.items()}
        except FileNotFoundError:
            pass
        except ValueError as exc:
            raise ValueError(f"无法读取选择记录 {self._file}：{exc}") from exc

    def enabled(self, rel: str) -> bool:
        key = _key(rel)
        while key:
            if key in self._rules:
                return self._rules[key]
            key = key.rpartition("/")[0]
        return self._rules.get("", True)

    def set(self, rel: str, value: bool) -> None:
        key = _key(rel)
        if not key:
            self._rules = {} if value else {"": False}
            return
        self._rules = {
            path: flag for path, flag in self._rules.items()
            if path != key and not path.startswith(key + "/")
        }
        if self.enabled(key) != value:
            self._rules[key] = value

    def save(self) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile(
            mode="w", dir=self._file.parent, encoding="utf-8", delete=False
        )
        try:
            with tmp:
                json.dump(self._rules, tmp, ensure_ascii=False, sort_keys=True)
            os.replace(tmp.name, self._file)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _project_path(value: str, base: Path) -> Path:
    value = value.strip().strip('"')
    value = re.sub(r"\$\((?:ProjectDir|ProjectPath)\)", lambda _: str(base) + os.sep,
                   value, flags=re.I)
    value = os.path.expandvars(value)
    if re.search(r"\$\(|\$\$|%[\w()]+%", value):
        raise ValueError(f"无法解析工程路径 {value}（位于 {base}）")
    return (base / value.replace("\\", "/")).resolve()


def _symbols(value: str) -> list[str]:
    """Split Keil's comma/space-separated Define field, keeping macro arguments."""
    symbols = []
    start = 0
    depth = 0
    quote = ""
    for i, char in enumerate(value):
        if quote:
            if char == quote and (i == 0 or value[i - 1] != "\\"):
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif not depth and (char.isspace() or char in ",;"):
            if start < i:
                symbols.append(value[start:i])
            start = i + 1
    if quote or depth:
        raise ValueError(f"无效的 Keil 预处理符号定义：{value}")
    if start < len(value):
        symbols.append(value[start:])
    return symbols


def _misc_args(value: str, base: Path) -> list[str]:
    # Preserve Windows backslashes and quoted path components. Only compiler
    # arguments that affect the parsed C source belong in this translation.
    words = iter(re.findall(r"""(?:[^\s"']+|"[^"]*"|'[^']*')+""", value))
    result = []
    for word in words:
        if word in ("-include", "--preinclude", "-isystem", "-iquote", "-imacros"):
            operand = next(words, "")
            if not operand:
                raise ValueError(f"Keil 选项 {word} 缺少路径")
            result.extend(["-include" if word == "--preinclude" else word,
                           str(_project_path(operand, base))])
        elif word.startswith("--preinclude="):
            result.extend(["-include", str(_project_path(word.split("=", 1)[1], base))])
        elif word[:2] in ("-I", "-D", "-U"):
            operand = word[2:] or next(words, "")
            if not operand:
                raise ValueError(f"Keil 选项 {word} 缺少参数")
            if word[:2] == "-I":
                operand = str(_project_path(operand, base))
            result.append(word[:2] + operand)
        elif word.startswith(("-std=", "-mcpu=", "-march=", "-mfpu=", "-mfloat-abi=")):
            result.append(word)
        elif word in ("--c99", "--c90"):
            result.append("-std=" + word[2:])
        elif word.startswith(("@", "--via", "-Wp,")):
            raise ValueError(f"无法展开 Keil 编译选项：{word}")
    return result


def _controls(option: ET.Element | None, base: Path) -> list[str]:
    if option is None:
        return []
    item = option.find(".//Cads/VariousControls")
    if item is None:
        return []
    args = []
    for field, flag in (("Define", "-D"), ("Undefine", "-U")):
        args.extend(flag + val for val in _symbols(item.findtext(field, "")))
    for path in item.findtext("IncludePath", "").split(";"):
        if path.strip():
            args.append("-I" + str(_project_path(path, base)))
    args.extend(_misc_args(item.findtext("MiscControls", ""), base))
    return args


@dataclass
class Target:
    label: str
    sources: tuple[Path, ...]
    _args: tuple[str, ...]
    _overrides: dict[Path, tuple[str, ...]]

    def args_for(self, path: Path) -> list[str]:
        return [*self._args, *self._overrides.get(path.resolve(), ())]


def _mdk_arm_root() -> Path | None:
    if os.name == "nt":
        import winreg
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Keil\Products\MDK",
                                    0, winreg.KEY_READ | view) as key:
                    folder = Path(winreg.QueryValueEx(key, "Path")[0])
                return folder / "ARM" if (folder / "ARM").is_dir() else folder
            except OSError:
                continue
    return None


def _library_args(element: ET.Element, base: Path, mdk: Path | None) -> list[str]:
    # Use the selected installation's licensed headers in place, after user
    # include paths and libclang's own compiler-provided headers.
    selected = element.findtext("pCCUsed", "").split("::")
    compiler = "ARMCC" if element.findtext("uAC6") == "0" else "ARMCLANG"
    if selected[0].startswith("5"):
        compiler = "ARMCC"
    candidates = []
    bin_path = element.findtext("TargetOption/TargetCommonOption/BinPath", "").strip()
    if bin_path:
        candidates.append(_project_path(bin_path, base).parent / "include")
    if len(selected) >= 3:
        tool_path = Path(selected[2].strip().strip('"'))
        if tool_path.is_absolute():
            candidates.append(tool_path / "include")
        elif mdk:
            candidates.append(mdk / tool_path / "include")
    if mdk:
        candidates.append(mdk / compiler / "include")
    binary = which(compiler.lower() + ".exe")
    if binary:
        candidates.append(Path(binary).parent.parent / "include")
    args = ["-fdeclspec"] if compiler == "ARMCC" else []
    for candidate in candidates:
        if (candidate / "string.h").is_file():
            return [*args, "-idirafter", str(candidate)]
    return args


def _rte_args(document: ET.Element, name: str, base: Path, mdk: Path | None) -> list[str]:
    components = [
        c for c in document.findall("RTE/components/component")
        if any(t.get("name") == name for t in c.findall("targetInfos/targetInfo"))
    ]
    if not components:
        return []
    args = ["-D_RTE_=1"]
    generated = base / "RTE" / ("_" + re.sub(r"[^\w.-]", "_", name))
    if generated.is_dir():
        args.append("-I" + str(generated))
    pack_roots = [Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Arm/Packs"]
    if os.environ.get("CMSIS_PACK_ROOT"):
        pack_roots.insert(0, Path(os.environ["CMSIS_PACK_ROOT"]))
    if mdk:
        pack_roots.append(mdk / "PACK")
    for component in components:
        package = component.find("package")
        if component.get("Cgroup") != "CORE" or package is None:
            continue
        if package.get("vendor") != "ARM" or package.get("name") != "CMSIS":
            continue
        for folder in pack_roots:
            core = folder / "ARM/CMSIS" / package.get("version", "") / "CMSIS/Core/Include"
            if core.is_dir():
                args.append("-I" + str(core))
                break
    return args


def _target(element: ET.Element, project: Path, root: Path,
            document: ET.Element, mdk: Path | None) -> Target:
    name = element.findtext("TargetName", "").strip()
    if not name:
        raise ValueError("Target 缺少 TargetName")
    base = project.parent
    option = element.find("TargetOption")
    common = element.find("TargetOption/TargetCommonOption")
    args = ["-target", "arm-none-eabi", "-ffreestanding"]
    # Keil records the selected compiler's integer version before the display
    # string, e.g. 6070000::V6.7::.\ARMCLANG. CMSIS tests this exact macro.
    version = re.match(r"(\d{7})::", element.findtext("pCCUsed", ""))
    if version and element.findtext("ToolsetName", "").upper() == "ARM-ADS":
        args.append("-D__ARMCC_VERSION=" + version[1])
        if version[1].startswith("5"):
            args.append("-D__CC_ARM=1")
    if common is not None:
        cpu = re.search(r'CPUTYPE\(\s*"?([^")]+)"?\s*\)', common.findtext("Cpu", ""), re.I)
        if cpu:
            cpu_name = cpu[1].strip().lower().replace("cortex-m0+", "cortex-m0plus")
            args.append("-mcpu=" + cpu_name)
        for path in common.findtext("IncludePath", "").split(";"):
            if path.strip():
                args.append("-I" + str(_project_path(path, base)))
    if element.findtext("TargetOption/TargetArmAds/ArmAdsMisc/useUlib") == "1":
        args.append("-D__MICROLIB=1")
    args.extend(_controls(option, base))
    args.extend(_rte_args(document, name, base, mdk))
    args.extend(_library_args(element, base, mdk))

    sources = []
    overrides = {}
    for group in element.findall("Groups/Group"):
        group_option = group.find("GroupOption")
        group_args = _controls(group_option, base)
        group_enabled = group.findtext("GroupOption/CommonProperty/IncludeInBuild") != "0"
        for file in group.findall("Files/File"):
            raw = file.findtext("FilePath", "").strip()
            if not raw or not raw.lower().endswith((".c", ".h")):
                continue
            path = _project_path(raw, base)
            file_args = _controls(file.find("FileOption"), base)
            overrides[path] = tuple(group_args + file_args)
            include = file.findtext("FileOption/CommonProperty/IncludeInBuild")
            enabled = group_enabled if include in (None, "2") else include == "1"
            if enabled and path.suffix.lower() == ".c":
                sources.append(path)
    label = f"{project.relative_to(root).as_posix()} · {name}"
    return Target(label, tuple(dict.fromkeys(sources)), tuple(args), overrides)


def load_targets(root: Path) -> list[Target]:
    result = []
    mdk = _mdk_arm_root()
    for project in _files(root, {".uvprojx"}):
        try:
            document = ET.parse(project).getroot()
            for node in document.iter():
                node.tag = node.tag.rsplit("}", 1)[-1]
            targets = document.findall("Targets/Target")
            if not targets:
                raise ValueError("未找到可用的 Target")
            result.extend(_target(node, project, root, document, mdk) for node in targets)
        except (ValueError, ET.ParseError, LookupError) as exc:
            raise ValueError(f"无法读取 Keil 工程 {project}：{exc}") from exc
    return result
