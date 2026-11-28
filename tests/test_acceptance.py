import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from codeguard.model import export_csv, status
from codeguard.project import Selection, load_targets, scan
from codeguard.review import run_review


PROJECT = """<Project><Targets><Target><TargetName>板卡 A</TargetName>
<TargetOption><TargetArmAds><Cads><VariousControls>
<Define>BOARD_A=1</Define><IncludePath>../Drivers</IncludePath>
</VariousControls></Cads></TargetArmAds></TargetOption><Groups><Group><Files>
<File><FilePath>../App/sensor.c</FilePath></File>
<File><FilePath>../App/debug.c</FilePath></File>
</Files></Group></Groups></Target></Targets></Project>"""

TYPES = """#ifndef TYPES_H
#define TYPES_H
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
typedef uint8_t U8;
typedef bool BOOL;
extern U8 vendor_name;
#endif
"""


class KeilReview(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "中文工程"
        self.write("MDK/board.uvprojx", PROJECT)
        self.write("Drivers/types.h", TYPES)
        self.write("App/debug.c", '#include "types.h"\n')
        self.target, = load_targets(self.root)

    def write(self, path, content):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def review(self, *selected):
        return run_review(self.root, set(selected), self.target)

    def test_scan_and_remember_directory_with_file_exceptions(self):
        self.write("App/extra.C", "")
        self.assertEqual(set(scan(self.root)), {"Drivers/types.h", "App/debug.c", "App/extra.C"})
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root.parent / "profile")):
            selection = Selection(self.root)
            self.assertTrue(all(selection.enabled(p) for p in scan(self.root)))
            selection.set("Drivers", False)
            selection.set("App/debug.c", False)
            selection.save()
            restored = Selection(self.root)
            self.assertFalse(restored.enabled("Drivers/new.h"))
            self.assertFalse(restored.enabled("App/debug.c"))
            self.assertTrue(restored.enabled("App/extra.C"))
            restored.set("Drivers/types.h", True)
            restored.save()
            self.assertTrue(Selection(self.root).enabled("Drivers/types.h"))
            self.assertFalse(Selection(self.root).enabled("Drivers/new.h"))

    def test_all_scopes_and_parameter_spelling(self):
        self.write("App/sensor.c", """#include "types.h"
#if BOARD_A
U8 u8DeviceId, badGlobal;
static U8 su8ErrorCode, badStatic;
BOOL bReady, ready;
U8 *ptrTxBuffer, *badGlobalPtr;
static U8 *sptrTxBuffer, *badStaticPtr;
void review(U8 u8_mode, U8 u8_Retry, U8 u8_RetryCount, U8 u8_retry_count,
            U8 u8RetryCount, U8 *ptr_data, U8 *badParamPtr) {
    U8 _u8RetryCount, badLocal;
    static U8 _su8CallCount, badLocalStatic;
    U8 *_ptrBuffer, *badLocalPtr;
    static U8 *_sptrBuffer, *badStaticLocalPtr;
}
#else
U8 disabled_branch;
#endif
""")
        findings = self.review("App/sensor.c")
        expected = {
            "badGlobal": 3, "badStatic": 4, "ready": 5, "badGlobalPtr": 6, "badStaticPtr": 7,
            "u8_retry_count": 8, "u8RetryCount": 9, "badParamPtr": 9, "badLocal": 10,
            "badLocalStatic": 11, "badLocalPtr": 12, "badStaticLocalPtr": 13,
        }
        self.assertEqual([(f.level, f.path) for f in findings],
                         [("错误", "App/sensor.c")] * len(expected), findings)
        self.assertEqual({f.name: f.line for f in findings}, expected)

    def test_fix_and_reexport(self):
        text = '#include "types.h"  \n\nstatic U8 u8ErrorCode;\t\n'
        header = "typedef int Example;  \n// comment\t\n"
        self.write("App/sensor.c", text)
        self.write("App/plain.h", header)
        report = self.root / "项目,报告.csv"
        for fix, outcome in ((False, "不通过"), (True, "通过")):
            if fix:
                self.write("App/sensor.c", text.replace("u8ErrorCode", "su8ErrorCode"))
            findings = self.review("App/sensor.c", "App/plain.h")
            self.assertEqual(status(findings), outcome, findings)
            self.assertEqual([(f.path, f.line, f.rule) for f in findings if f.level == "提醒"],
                             [("App/plain.h", 1, "头文件保护")])
            self.assertEqual([f.line for f in findings if f.level == "错误"], [] if fix else [3])
            export_csv(report, findings)
            with report.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual([(r["文件"], int(r["行号"]), r["级别"], r["规则"], r["说明"]) for r in rows],
                             [(f.path, f.line, f.level, f.rule, f.message) for f in findings])
        self.write("App/plain.h", "#pragma once\n" + header)
        self.assertEqual(self.review("App/sensor.c", "App/plain.h"), [])

    def test_selected_header_only_and_dependency_errors(self):
        self.write("App/shared.h", '#ifndef SHARED_H\n#define SHARED_H\n#include "types.h"\n'
                                    'extern U8 wrong_global;\n#endif\n')
        for name in ("sensor", "debug"):
            self.write("App/" + name + ".c", '#include "shared.h"\n')
        findings = self.review("App/shared.h")
        self.assertEqual([(f.path, f.line, f.name) for f in findings],
                         [("App/shared.h", 4, "wrong_global")])
        (self.root / "Drivers/types.h").unlink()
        self.assertEqual(status(self.review("App/shared.h")), "审查不完整")
        self.assertEqual(status(self.review("App/deleted.c")), "审查不完整")


if __name__ == "__main__":
    unittest.main()
