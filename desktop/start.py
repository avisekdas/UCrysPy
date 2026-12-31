"""Entry point for the frozen Qt desktop application."""
import os
import sys

if sys.platform == 'win32':
    from multiprocessing import freeze_support
    freeze_support()

# Leave CPU capacity available for the Qt and VTK event loop during live analysis.
os.environ.setdefault('OMP_NUM_THREADS', '2')
os.environ.setdefault('VTK_SMP_MAX_THREADS', '4')

from ucryspy_qt.__main__ import main

if __name__ == '__main__':
    raise SystemExit(main())
