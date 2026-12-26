"""Optional standard-library directory dialog; the main tool remains a CLI."""
from pathlib import Path


class PickerUnavailable(Exception):
    """Tk or a graphical desktop is unavailable; allow terminal input instead."""


def choose_game_directory():
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as error:
        raise PickerUnavailable("当前 Python 未提供 Tkinter") from error
    owner = None
    try:
        owner = tk.Tk()
        owner.withdraw()
        result = filedialog.askdirectory(parent=owner, title="选择 NEODITRONIX 游戏文件夹",
                                         initialdir=str(Path.home()), mustexist=True)
        return str(result) if result else None
    except tk.TclError as error:
        raise PickerUnavailable("无法打开图形路径选择窗口") from error
    finally:
        if owner is not None:
            try:
                owner.destroy()
            except tk.TclError:
                pass
