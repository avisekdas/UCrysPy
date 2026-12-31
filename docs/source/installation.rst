Install and open UCrysPy
========================

A built UCrysPy distribution includes its Python runtime, Qt, VTK, and
scientific libraries. It runs locally and can open trajectory files without an
internet connection.

macOS
-----

1. Check **Apple menu → About This Mac**. The prebuilt archive is for Macs
   with an Apple chip. The minimum macOS version for the supplied bundle is
   listed in **START-HERE.txt** in that archive.
2. Double-click the macOS ZIP in Finder and wait for extraction.
3. Move **UCrysPy.app** into **Applications** (or into your own folder).
4. Open **UCrysPy.app**. The viewport opens with the FCC example.
5. Use **Upload** to open a local GSD or POS trajectory.

The supplied local build has an ad-hoc signature. If Gatekeeper blocks it
after downloading, verify that it came from your trusted distributor. Then
open **System Settings → Privacy & Security** and use **Open Anyway** for
UCrysPy if macOS offers it. For a managed Mac, follow the instructions from
your administrator. A distributor can sign with Developer ID and notarize
the app before sharing it broadly.

On an Intel Mac, build the source kit with an Intel Python on an Intel
machine. Keep the full app bundle together when moving it.

Windows
-------

1. Obtain the Windows build from your distributor, or create it from the
   cross-platform kit using :doc:`building`.
2. Right-click the Windows ZIP, select **Extract All**, and choose a writable
   folder.
3. Open the extracted **UCrysPy** folder and double-click **UCrysPy.exe**.
   Keep **_internal** in the same folder as the executable.
4. Use **Upload** to open a GSD or POS file.

If Windows SmartScreen blocks an unsigned distribution, verify its origin
with the distributor. A signed build is preferable for general distribution.
On a managed machine, follow the organization's installation policy.

Linux
-----

1. Obtain the Linux build for your Linux distribution and CPU architecture,
   or create it with :doc:`building`. A build made on a newer Linux release
   can require newer system libraries.
2. Extract the ZIP into a directory where you have write access. Preserve
   symbolic links and file permissions. The command-line `unzip` utility
   preserves them in archives made by the included build workflow.
3. Enter the **UCrysPy** directory and run the launcher.

   .. code-block:: bash

      cd UCrysPy
      chmod +x UCrysPy
      ./UCrysPy

4. Use a graphical desktop session with working OpenGL. If Qt reports a
   missing **xcb** plugin dependency, install the graphics and XCB system
   libraries listed in :doc:`building`.

Open the app in your desktop session so VTK can use its OpenGL renderer.
For a display-managed server, launch with access to its graphical display.

Included manual
---------------

Open **docs/html/index.html** from the source kit or the corresponding
**docs/index.html** in the ready-to-run macOS archive.
