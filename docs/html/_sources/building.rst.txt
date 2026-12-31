Build a standalone release
==========================

The cross-platform ZIP contains the source, build script, and the offline
manual. Build on the target platform and CPU architecture. A build needs
Python and package downloads. Distributing the output folder or app gives
other users a self-contained application they can open without Python,
pip, or a virtual environment.

Windows x64
-----------

1. Install 64-bit Python 3.13 from Python.org. Check **Add Python to PATH**
   during installation or use the Windows `py` launcher.
2. Extract the source kit. Open PowerShell in the top-level extracted folder,
   where `pyproject.toml` is located.
3. Run:

   .. code-block:: powershell

      py -3.13 -m pip install ".[build]"
      py -3.13 desktop/build.py

4. Open **dist\standalone\UCrysPy\UCrysPy.exe**. To distribute it,
   archive the entire **UCrysPy** folder.

Ubuntu and Debian Linux
-----------------------

1. Install Python 3.13 for your distribution and the OpenGL and Qt libraries.
   The following example is for Ubuntu. For the app to start, install the
   graphics libraries on the user's machine if the distribution lacks them.

   .. code-block:: bash

      sudo apt update
      sudo apt install libgl1 libegl1 libxkbcommon-x11-0 libxcb-cursor0 \
        libxcb-icccm4 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0

2. Extract the source kit. Open a terminal in its top-level folder.
3. Run with a build Python that permits package installs, such as a user
   installation of Python 3.13. If the distribution marks its system Python
   as externally managed, use the included build workflow or a separate
   user installation of Python on the build machine.

   .. code-block:: bash

      python3.13 -m pip install ".[build]"
      python3.13 desktop/build.py

4. Run **dist/standalone/UCrysPy/UCrysPy**. To distribute the executable and
   libraries, archive the entire **UCrysPy** folder and preserve symlinks.

   .. code-block:: bash

      cd dist/standalone
      zip -y -r UCrysPy-Linux.zip UCrysPy

macOS
-----

1. Install a Python 3.13 build for the target architecture. Install Xcode
   Command Line Tools if the system lacks the signing tools.
2. Extract the source kit and open Terminal in the top-level folder.
3. Run:

   .. code-block:: bash

      python3.13 -m pip install ".[build]"
      python3.13 desktop/build.py

4. Open **dist/standalone/UCrysPy.app**. To distribute the complete app
   bundle with its symlinks, use:

   .. code-block:: bash

      ditto -c -k --keepParent dist/standalone/UCrysPy.app UCrysPy-macOS.zip

The script records the highest minimum macOS version declared by the
bundled native binaries. If your target Mac runs an older system, use
a compatible Python and dependency build. The local build is ad-hoc
signed. Developer ID signing and notarization require your own Apple
Developer credentials.

Automated builds and checks
---------------------------

For separate operating systems, put the extracted source kit at the root
of a GitHub repository. In **Actions**, choose **Build UCrysPy desktop**
and select **Run workflow**. Download the OS-specific artifact after its
job completes. The included workflow runs the runtime check on Windows
and macOS and exercises the desktop under a virtual display on Linux.

To run a check locally, pass an output path after either of these flags to
the platform's executable:

- **--check-runtime** runs without a display and checks Qt/VTK imports,
  GSD input, FFT, RDF and BOD, FCC reconstruction and space group.
- **--self-test** uses a graphical session and exercises the viewport,
  selection, playback, charts, editors and exports.

For a Mac binary, use the executable inside **Contents/MacOS/UCrysPy**.
For a source checkout with dependencies available, use
`python -m ucryspy --self-test check.json`.

Documentation
-------------

The Read the Docs configuration is provided at the root of the source kit.
To regenerate the offline HTML on a build machine, use:

.. code-block:: bash

   python -m pip install ".[docs]"
   python -m sphinx -W -b html docs/source docs/html
