"""Build the self-contained application from the installed build environment."""
from pathlib import Path
import argparse
import plistlib
import subprocess
import sys


def minimum_macos(app):
    """Honor the highest macOS minimum declared by any bundled native library."""
    from macholib.MachO import MachO
    from macholib.mach_o import LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX
    versions = [(11, 0, 0)]
    magic = (b'\xcf\xfa\xed\xfe', b'\xfe\xed\xfa\xcf', b'\xca\xfe\xba\xbe')
    for path in app.rglob('*'):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open('rb') as stream:
            if stream.read(4) not in magic:
                continue
        for header in MachO(str(path)).headers:
            for lc, cmd, data in header.commands:
                value = cmd.minos if lc.cmd == LC_BUILD_VERSION else cmd.version if lc.cmd == LC_VERSION_MIN_MACOSX else None
                if value:
                    versions.append((value >> 16, (value >> 8) & 255, value & 255))
    return max(versions)


def finalize_macos(app):
    plist = app / 'Contents' / 'Info.plist'
    with plist.open('rb') as stream:
        info = plistlib.load(stream)
    info['LSMinimumSystemVersion'] = '.'.join(map(str, minimum_macos(app)))
    info['NSHighResolutionCapable'] = True
    info['CFBundleShortVersionString'] = '0.2.9'
    info['CFBundleVersion'] = '0.2.9'
    info['CFBundleDisplayName'] = 'UCrysPy'
    with plist.open('wb') as stream:
        plistlib.dump(info, stream)
    subprocess.run(['codesign', '--force', '--sign', '-', str(app)], check=True)
    subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], check=True)


def build():
    parser = argparse.ArgumentParser(description="Freeze UCrysPy for this machine's OS and architecture")
    parser.add_argument('--console', action='store_true', help='keep the terminal for build diagnostics')
    opts = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = root / 'dist' / 'standalone'
    args = [sys.executable, '-m', 'PyInstaller', '--noconfirm',
            '--onedir', '--name', 'UCrysPy',
            '--distpath', str(output), '--workpath', str(root / 'build' / 'standalone'),
            '--specpath', str(root / 'build' / 'standalone-spec'),
            '--paths', str(root), '--collect-data', 'parsnip',
            '--icon', str(root / 'ucryspy_qt' / 'U_logo.png'),
            '--hidden-import', 'numpy.fft', '--hidden-import', 'numpy.fft._pocketfft',
            '--hidden-import', 'vtkmodules.vtkRenderingOpenGL2',
            '--hidden-import', 'vtkmodules.vtkRenderingFreeType',
            '--hidden-import', 'vtkmodules.vtkInteractionStyle',
            '--exclude-module', 'PyQt5', '--exclude-module', 'PyQt6',
            '--exclude-module', 'PySide2', '--exclude-module', 'streamlit',
            '--add-data', f'{root / "ucryspy_qt" / "U_logo.png"}:ucryspy_qt',
            '--add-data', f'{root / "ucryspy_web" / "linked_plot" / "palette.json"}:ucryspy_web/linked_plot']
    if sys.platform in ('darwin', 'win32') and not opts.console:
        args.append('--windowed')
        if sys.platform == 'darwin':
            args += ['--osx-bundle-identifier', 'org.ucryspy.desktop']
    for package in ('freud', 'gsd', 'garnett', 'spglib', 'pyvista'):
        args += ['--collect-all', package]
    subprocess.run([*args, str(root / 'desktop' / 'start.py')], cwd=root, check=True)
    if sys.platform == 'darwin' and not opts.console:
        app = output / 'UCrysPy.app'
        finalize_macos(app)
        print(f'Standalone app: {app}', flush=True)
    else:
        print(f'Standalone distribution: {output / "UCrysPy"}', flush=True)


if __name__ == '__main__':
    build()
