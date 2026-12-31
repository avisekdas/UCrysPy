"""UCrysPy: structural exploration and analysis of periodic simulation snapshots."""

__version__ = "0.2.9"


def main():
    """Launch the native UCrysPy desktop application."""
    from ucryspy_qt.__main__ import main as launch
    return launch()


def browser_main():
    """Launch the optional browser-based workspace."""
    from ucryspy_web.cli import main as launch
    return launch()
