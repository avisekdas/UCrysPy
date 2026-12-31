"""Start the local Qt application."""
from pathlib import Path
import argparse
import sys

from PySide6.QtWidgets import QApplication
from .window import Window


def main():
    parser = argparse.ArgumentParser(description='UCrysPy native Qt/VTK workspace')
    parser.add_argument('trajectory', nargs='?', type=Path)
    parser.add_argument('--self-test', type=Path)
    parser.add_argument('--check-runtime', type=Path)
    args = parser.parse_args()
    if args.check_runtime:
        from .self_test import run_runtime
        return run_runtime(args.check_runtime)
    app = QApplication([sys.argv[0]])
    app.setApplicationName('UCrysPy')
    app.setOrganizationName('UCrysPy')
    if args.self_test:
        from PySide6.QtCore import QTimer
        from .self_test import run
        QTimer.singleShot(0, lambda: app.exit(run(app, args.self_test)))
        return app.exec()
    window = Window()
    window.show()
    if args.trajectory:
        window.run(lambda: window.open_file(args.trajectory))
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
