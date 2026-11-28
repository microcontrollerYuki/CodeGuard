import ctypes
import sys
from pathlib import Path

from codeguard.gui import main


if __name__ == "__main__":
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    main(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
