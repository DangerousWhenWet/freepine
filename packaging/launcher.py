"""The entry script of the PyInstaller package (ADR-0030)."""

import multiprocessing
import sys

from open_label.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # the native window runs in a child process
    sys.exit(main())
elif __name__ == "__mp_main__":
    main()  # NiceGUI's native window process; it must not exit here
