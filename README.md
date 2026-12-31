# UCrysPy Desktop 0.2.9

**Structural exploration and analysis**

UCrysPy is a local Qt and VTK application for inspecting periodic simulations, measuring structural order, and reconstructing crystal unit cells. It opens GSD and POS trajectories and includes a 256-site FCC example.

## Start here

- **Apple Silicon Mac** — Extract the prebuilt macOS ZIP, move **UCrysPy.app** to Applications, and open it. The app contains Qt, VTK, Python, and the scientific libraries. It runs offline.
- **Windows, Linux, or a different Mac** — Use the cross-platform source and build kit. Follow the matching section of the manual to build on the target operating system. Once built, the resulting app or executable folder runs without a Python installation or environment on the user's computer.

Open **docs/html/index.html** in a browser for the complete offline manual. The manual covers installation, native builds, trajectory navigation, visualization, particle modifications, live analysis, and unit-cell detection. The Read the Docs sources are in **docs/source**.

## A first analysis

1. Start UCrysPy with the built-in FCC example, then expand **Unit cell detection (UCrysPy)** in **Analysis controls**.
2. Select **Calculate RDF** and **Identify environments**. The defaults are suitable for the example.
3. Select **Bravais lattice** and **Accept Bravais subset and detect class**.
4. Select **Search candidate cells** and **Determine space group and basis**. The example should produce an F-centered cubic cell with volume 1 and space group 225.
5. Use **Download cell and site IDs** to export the result. Use **Save image** to export the viewport as a PNG.

## Build and verify

On a build machine with Python 3.13 on the target OS, run these commands from the source folder. On Linux, install the graphics system libraries in the manual first.

```sh
python -m pip install ".[build]"
python desktop/build.py
```

The standalone output is in **dist/standalone**. The GitHub Actions workflow in this kit can also run the builds on separate native runners. The **--check-runtime** and **--self-test** options write JSON reports for the bundled scientific runtime and the desktop workflows, respectively. The desktop check requires a graphical session.

[UCrysPy method paper](https://www.sciencedirect.com/science/article/abs/pii/S0010465526001438)
