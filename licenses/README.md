# Third-party components

The standalone UCrysPy build uses Qt, PySide6 and Shiboken6 6.10.3 as
separate, dynamically loaded libraries. The LGPLv3 and GPLv3 license texts
are provided in this folder. The upstream sources and build instructions
are available at the addresses below.

- Qt 6.10.3 source packages. https://download.qt.io/archive/qt/6.10/6.10.3/submodules/
- PySide6 and Shiboken6 6.10.3 source. https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.10.3
- Qt for Python build instructions. https://doc.qt.io/qtforpython-6.10/building_from_source/index.html
- VTK 9.7.3 source and licenses. https://github.com/Kitware/VTK/tree/v9.7.3
- Python source and license. https://www.python.org/downloads/source/

The source kit can rebuild UCrysPy with a compatible replacement of the
Qt libraries using the steps in the manual. The packaged dependency
metadata and license notices installed by the distribution wheels are
retained with the standalone application where collected by the freezer.
