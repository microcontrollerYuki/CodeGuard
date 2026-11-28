# CodeGuard

CodeGuard 是面向 **Windows 和 Keil MDK** 的 C 代码审查工具。它读取 `.uvprojx` 的目标配置，用 Clang 识别变量的类型、作用域和 `static` 属性，再按工程约定检查命名。你可以只勾选自己的模块，继续使用厂商头文件提供的类型和接口。

## 从源码启动

在 Windows x64 上安装 Python 3.12，在 PowerShell 中执行以下命令。首次准备 Clang 内置头文件时需要联网，脚本会校验下载文件的 SHA-256。

```powershell
git clone https://github.com/microcontrollerYuki/CodeGuard.git
cd CodeGuard
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\prepare_headers.py
.\.venv\Scripts\python.exe CodeGuard.pyw
```

## 审查一个工程

1. 点击 **打开项目目录**，选择包含源码和 `.uvprojx` 的共同上级目录。工具会递归列出所有 `.c` 和 `.h` 文件，首次默认全选。
2. 选择 **Keil 目标**，按目录或单个文件取消勾选。例如取消 `Drivers/` 后，工具仍可读取其中的 `U8` 定义，只在选中的文件里报告命名问题。下次打开同一工程时会恢复勾选状态。
3. 点击 **开始审查**。结果会列出文件、行号、违规名称和规则说明。修改源码后可以复查，也可以点击 **导出 CSV**，在 Excel 中按文件或级别筛选。

命名违规会使审查不通过。头文件缺少重复包含保护时只作提醒，普通行末的空格和制表符会被忽略。如果缺少芯片包头文件或目标配置导致解析失败，结果会显示 **审查不完整**，并列出原因。

## 命名示例

| 声明位置 | 变量 | 指针 |
| --- | --- | --- |
| 文件作用域 | `u8DeviceId`、`bReady`（`BOOL`） | `ptrTxBuffer` |
| 文件作用域，`static` | `su8ErrorCode` | `sptrTxBuffer` |
| 函数内 | `_u8RetryCount` | `_ptrBuffer` |
| 函数内，`static` | `_su8CallCount` | `_sptrBuffer` |
| 函数入参 | `u8_mode`、`u8_RetryCount` | `ptr_data` |

例如，形参 `U8 u8_RetryCount` 可以通过检查，`U8 u8_retry_count` 会报命名错误。标量前缀覆盖项目中的 `S8` 至 `S64`、`U8` 至 `U64`、`F32`、`F64` 和 `BOOL` 等约定别名。

## 测试与打包

在完成源码启动所需的环境准备后，可运行验收测试，并生成包含图形界面和解析器的单文件程序 `dist/CodeGuard.exe`。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip install PyInstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm CodeGuard.spec
```

有关 Keil 依赖、报告字段和完整验收用例，参见[使用说明](Docs/使用说明.md)和[需求与验收清单](Docs/需求访谈.md)。
