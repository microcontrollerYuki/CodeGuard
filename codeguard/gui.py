"""Windows desktop interface for selecting and reviewing a C project."""

from collections import Counter, defaultdict
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .model import export_csv, status
from .project import Selection, load_targets, scan
from .review import run_review


INK = "#172a38"
MUTED = "#526576"
PAPER = "#ffffff"
SURFACE = "#f3f6f8"
TEAL = "#086b67"


def _styles(window):
    style = ttk.Style(window)
    style.theme_use("clam")
    window.option_add("*Font", ("Microsoft YaHei UI", 10))
    style.configure(".", font=("Microsoft YaHei UI", 10), foreground=INK)
    style.configure("TFrame", background=SURFACE)
    style.configure("TLabel", background=SURFACE)
    style.configure("Card.TFrame", background=PAPER)
    style.configure("Card.TLabel", background=PAPER)
    style.configure("Title.TLabel", background=PAPER, font=("Microsoft YaHei UI", 12, "bold"))
    style.configure("Quiet.TLabel", background=PAPER, foreground=MUTED)
    style.configure("TButton", background=PAPER, padding=(12, 6))
    style.map("TButton", background=[("active", "#e8f2f2")])
    style.configure("Primary.TButton", background=TEAL, foreground=PAPER,
                    font=("Microsoft YaHei UI", 10, "bold"), padding=(18, 7))
    style.map("Primary.TButton", background=[("disabled", "#dce5e9"), ("active", "#075855")],
              foreground=[("disabled", "#526576")])
    style.configure("Treeview", rowheight=29, background=PAPER, fieldbackground=PAPER,
                    borderwidth=0)
    style.map("Treeview", background=[("selected", "#d7eceb")],
              foreground=[("selected", INK)])
    style.configure("Treeview.Heading", background="#eaf0f3", padding=(4, 5),
                    font=("Microsoft YaHei UI", 9, "bold"))
    style.configure("TCombobox", padding=4)


def _checkbox(master, state):
    image = tk.PhotoImage(master=master, width=18, height=18)
    border = "#738493" if state == "off" else TEAL
    image.put(border, to=(1, 1, 16, 16))
    image.put(PAPER if state == "off" else TEAL, to=(2, 2, 15, 15))
    if state == "mixed":
        image.put(PAPER, to=(4, 8, 13, 10))
    elif state == "on":
        for x, y in ((4, 8), (5, 9), (6, 10), (7, 9), (8, 8), (9, 7), (10, 6), (11, 5)):
            image.put(PAPER, to=(x, y, x + 2, y + 2))
    return image


class App:
    def __init__(self, window):
        self.window = window
        self.root = None
        self.targets = []
        self.selection = None
        self.files = set()
        self.selected = set()
        self.children = {}
        self.total = {}
        self.checked = {}
        self.findings = None
        self.busy = False
        self.events = Queue()
        self.progress_text = tk.StringVar(value="就绪")
        self.location = tk.StringVar(value="尚未打开项目")
        self.scope = tk.StringVar(value="0 个文件")
        self.summary = tk.StringVar(value="尚未审查")
        self.icons = {s: _checkbox(window, s) for s in ("off", "mixed", "on")}
        self._layout()
        self._controls()
        window.after(80, self._poll)

    def _layout(self):
        self.window.title("CodeGuard · C 代码审查")
        self.window.geometry("1190x740")
        self.window.minsize(800, 490)
        self.window.configure(background=SURFACE)
        header = tk.Frame(self.window, background=INK, padx=22, pady=12)
        header.pack(fill="x")
        header.columnconfigure(0, weight=1)
        tk.Label(header, text="CodeGuard", foreground=PAPER, background=INK,
                 font=("Segoe UI", 20, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(header, textvariable=self.location, foreground="#c3d6dd", background=INK,
                 anchor="w").grid(row=1, column=0, sticky="ew")
        self.open_button = ttk.Button(header, text="打开项目目录…", command=self._choose_project)
        self.open_button.grid(row=0, rowspan=2, column=1, padx=(12, 0))

        toolbar = ttk.Frame(self.window, padding=(18, 10))
        toolbar.pack(fill="x")
        toolbar.columnconfigure(1, weight=1)
        ttk.Label(toolbar, text="Keil 目标").grid(row=0, column=0, padx=(0, 10))
        self.target_box = ttk.Combobox(toolbar, state="disabled", width=40)
        self.target_box.grid(row=0, column=1, sticky="ew")
        self.target_box.bind("<<ComboboxSelected>>", lambda _: self._clear_results())
        self.review_button = ttk.Button(toolbar, text="开始审查", style="Primary.TButton",
                                        command=self._start_review)
        self.review_button.grid(row=0, column=2, padx=(15, 0))

        panels = ttk.Panedwindow(self.window, orient="horizontal")
        panels.pack(fill="both", expand=True, padx=16)
        left = ttk.Frame(panels, style="Card.TFrame", padding=(8, 6))
        right = ttk.Frame(panels, style="Card.TFrame", padding=(8, 6))
        panels.add(left, weight=0)
        panels.add(right, weight=1)

        tree_title = ttk.Frame(left, style="Card.TFrame", padding=(4, 4, 4, 8))
        tree_title.pack(fill="x")
        ttk.Label(tree_title, text="审查范围", style="Title.TLabel").pack(side="left")
        ttk.Label(tree_title, textvariable=self.scope, style="Quiet.TLabel").pack(side="right")
        self.tree = self._scrollable_tree(left, show="tree", selectmode="browse", height=15)
        self.tree.column("#0", width=260, minwidth=130)
        self.tree.bind("<Button-1>", self._tree_click)
        self.tree.bind("<space>", self._tree_space)
        ttk.Label(left, text="点击复选框或按空格切换勾选", style="Quiet.TLabel").pack(
            anchor="w", padx=4, pady=(6, 2))

        result_header = ttk.Frame(right, style="Card.TFrame", padding=(4, 2, 2, 5))
        result_header.pack(fill="x")
        ttk.Label(result_header, text="审查结果", style="Title.TLabel").pack(side="left")
        self.export_button = ttk.Button(result_header, text="导出 CSV…", command=self._export)
        self.export_button.pack(side="right")
        self.summary_label = ttk.Label(right, textvariable=self.summary, style="Quiet.TLabel")
        self.summary_label.pack(anchor="w", padx=4, pady=(1, 8))
        columns = (("level", "级别", 66), ("path", "文件", 164), ("line", "行", 48),
                   ("rule", "规则", 100), ("name", "名称", 110), ("message", "说明", 262))
        self.grid = self._scrollable_tree(right, columns=[item[0] for item in columns],
                                          show="headings", selectmode="browse")
        for field, label, width in columns:
            self.grid.heading(field, text=label, anchor="w")
            self.grid.column(field, width=width, minwidth=width // 2,
                             stretch=field in {"path", "message"})
        for level, color in (("错误", "#a02c27"), ("提醒", "#805700"), ("未完成", "#87511b")):
            self.grid.tag_configure(level, foreground=color)
        self.detail = ttk.Label(right, text="", style="Card.TLabel", wraplength=560)
        self.detail.pack(fill="x", padx=4, pady=(5, 2))
        self.grid.bind("<<TreeviewSelect>>", self._show_detail)
        self.grid.bind("<Configure>", lambda e: self.detail.configure(wraplength=max(120, e.width - 12)))
        ttk.Label(self.window, textvariable=self.progress_text, padding=(19, 7)).pack(fill="x")

    @staticmethod
    def _scrollable_tree(parent, **options):
        holder = ttk.Frame(parent, style="Card.TFrame")
        holder.pack(fill="both", expand=True)
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        tree = ttk.Treeview(holder, **options)
        tree.grid(row=0, column=0, sticky="nsew")
        ybar = ttk.Scrollbar(holder, orient="vertical", command=tree.yview)
        xbar = ttk.Scrollbar(holder, orient="horizontal", command=tree.xview)
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        return tree

    def _controls(self):
        self.open_button.configure(state="disabled" if self.busy else "normal")
        can_review = self.targets and self.selected and not self.busy
        self.review_button.configure(state="normal" if can_review else "disabled")
        self.target_box.configure(state="readonly" if self.targets and not self.busy else "disabled")
        can_export = self.findings is not None and not self.busy
        self.export_button.configure(state="normal" if can_export else "disabled")

    def _choose_project(self):
        path = filedialog.askdirectory(parent=self.window, title="选择 Keil 项目目录",
                                       initialdir=self.root, mustexist=True)
        if path:
            self.open_project(Path(path))

    def open_project(self, root):
        if self.busy:
            return
        self.busy = True
        self._controls()
        self.progress_text.set(f"正在扫描 {root}…")

        def load():
            try:
                payload = root, scan(root), load_targets(root), Selection(root)
                self.events.put(("project", payload))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        Thread(target=load, daemon=True).start()

    def _display_project(self, root, files, targets, selection):
        self.root, self.targets, self.selection = root, targets, selection
        self.files = set(files)
        self.selected = {rel for rel in self.files if selection.enabled(rel)}
        self.children = defaultdict(set)
        self.total = Counter()
        self.checked = Counter()
        for rel in self.files:
            node = rel
            checked = int(rel in self.selected)
            while node:
                self.total[node] += 1
                self.checked[node] += checked
                parent = node.rpartition("/")[0]
                self.children[parent].add(node)
                node = parent
        self.total[""] = len(self.files)
        self.checked[""] = len(self.selected)
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", iid="p:", text=root.name or str(root),
                         image=self._icon(""), open=True)
        pending = [""]
        while pending:
            parent = pending.pop()
            for rel in sorted(self.children[parent], key=lambda p: (p in self.files, p.casefold())):
                self.tree.insert("p:" + parent, "end", iid="p:" + rel,
                                 text=rel.rpartition("/")[2], image=self._icon(rel))
                if rel not in self.files:
                    pending.append(rel)
        self.location.set(str(root))
        self.target_box.configure(values=[t.label for t in targets])
        if targets:
            self.target_box.current(0)
        else:
            self.target_box.set("未找到 .uvprojx 工程")
        self._set_scope_text()
        self._clear_results()
        if not targets:
            self.progress_text.set("当前目录下未找到 .uvprojx 工程，请打开包含工程文件的目录。")
        elif not files:
            self.progress_text.set("当前目录下没有 .c 或 .h 文件。")

    def _icon(self, rel):
        count = self.checked[rel]
        if count == 0:
            return self.icons["off"]
        return self.icons["on" if count == self.total[rel] else "mixed"]

    def _set_scope_text(self):
        self.scope.set(f"已选 {len(self.selected)} / {len(self.files)}")

    def _tree_click(self, event):
        item = self.tree.identify_row(event.y)
        element = self.tree.identify_element(event.x, event.y)
        if not self.busy and item and "image" in element:
            self.tree.focus_set()
            self.tree.focus(item)
            self.tree.selection_set(item)
            self._toggle(item[2:])
            return "break"

    def _tree_space(self, _event):
        item = self.tree.focus()
        if item and not self.busy:
            self._toggle(item[2:])
        return "break"

    def _toggle(self, rel):
        if self.total[rel] == 0:
            return
        value = self.checked[rel] != self.total[rel]
        delta = (self.total[rel] if value else 0) - self.checked[rel]
        self.selection.set(rel, value)
        pending = [rel]
        while pending:
            child = pending.pop()
            self.checked[child] = self.total[child] if value else 0
            self.tree.item("p:" + child, image=self._icon(child))
            pending.extend(self.children.get(child, ()))
            if child in self.files:
                if value:
                    self.selected.add(child)
                else:
                    self.selected.discard(child)
        while rel:
            rel = rel.rpartition("/")[0]
            self.checked[rel] += delta
            self.tree.item("p:" + rel, image=self._icon(rel))
        self._set_scope_text()
        self._clear_results()
        try:
            self.selection.save()
        except OSError as exc:
            messagebox.showerror("无法保存勾选状态", str(exc), parent=self.window)

    def _clear_results(self):
        self.findings = None
        self.grid.delete(*self.grid.get_children())
        self.detail.configure(text="")
        self.summary.set("尚未审查")
        self.progress_text.set("可以开始审查" if self.selected and self.targets else "请选择审查范围")
        self._controls()

    def _start_review(self):
        if self.busy or not self.targets or not self.selected:
            return
        root = self.root
        selected = set(self.selected)
        target = self.targets[self.target_box.current()]
        self.busy = True
        self._clear_results()
        self.summary.set("正在审查…")
        self.progress_text.set("正在读取项目文件…")

        def review():
            try:
                findings = run_review(root, selected, target,
                                      progress=lambda text: self.events.put(("progress", text)))
                self.events.put(("review", findings))
            except Exception as exc:
                self.events.put(("error", str(exc)))

        Thread(target=review, daemon=True).start()

    def _poll(self):
        progress = None
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "progress":
                    progress = payload
                    continue
                progress = None
                self.busy = False
                if event == "project":
                    self._display_project(*payload)
                elif event == "review":
                    self._display_results(payload)
                else:
                    self.progress_text.set("操作未完成")
                    if self.summary.get() == "正在审查…":
                        self.summary.set("审查不完整")
                    messagebox.showerror("CodeGuard", payload, parent=self.window)
                self._controls()
        except Empty:
            pass
        if progress is not None:
            self.progress_text.set(progress)
        self.window.after(80, self._poll)

    def _display_results(self, findings):
        self.findings = findings
        counts = Counter(f.level for f in findings)
        self.summary.set(f"{status(findings)}    错误 {counts['错误']}    提醒 {counts['提醒']}    "
                         f"未完成 {counts['未完成']}")
        for f in findings:
            self.grid.insert("", "end", values=(f.level, f.path, f.line, f.rule, f.name, f.message),
                             tags=(f.level,))
        self.progress_text.set(f"本次审查已结束，共选中 {len(self.selected)} 个文件")

    def _show_detail(self, _event):
        items = self.grid.selection()
        if items:
            level, path, line, rule, name, message = self.grid.item(items[0], "values")
            self.detail.configure(text=f"{path} · 第 {line} 行    {rule}  {name}\n{message}")

    def _export(self):
        if self.findings is None or self.busy:
            return
        path = filedialog.asksaveasfilename(parent=self.window, title="导出审查报告",
                                            initialfile=f"{self.root.name}-审查报告.csv",
                                            defaultextension=".csv", filetypes=[("CSV 文件", "*.csv")])
        if path:
            try:
                export_csv(Path(path), self.findings)
                self.progress_text.set(f"报告已导出到 {path}")
            except OSError as exc:
                messagebox.showerror("导出失败", str(exc), parent=self.window)


def main(initial_root: Path | None = None):
    window = tk.Tk()
    _styles(window)
    app = App(window)
    if initial_root is not None:
        window.after_idle(lambda: app.open_project(Path(initial_root).resolve()))
    window.mainloop()
