# UCrysPy Desktop release verification

## 0.2.9 analysis section controls after unloading

The native desktop test opens parent and nested sections, unloads a GSD,
and checks that each section can still collapse and expand. Inputs and
actions that need data are disabled while the workspace is empty and
become available again when a trajectory is loaded. Section expansion
state is preserved.

## 0.2.8 rounded GSD polyhedra

A mixed GSD trajectory exercises two stored rounding radii and a sharp
type with the same core. The native check picks a particle on its rounded
silhouette and verifies volume scaling, orientation during playback, and
a changed radius on a later frame. Shared checks compare mesh bounds and
distances from the core, and verify that reconstructed cell and ambient
occlusion views use the same surface. The shared suites passed 38 Python
and 10 JavaScript tests.

## 0.2.7 collapsible modification tools

Volume fraction, Bonds, and Select particles start collapsed and expand
independently. The native check verifies that collapsing preserves the
volume fraction and visible bonds. Particle picking also continues in
the viewport when its section is collapsed. The shared suites passed
37 Python and 10 JavaScript tests.

## 0.2.6 type selection and ordered modifications

Mac desktop checks verify instant type isolation, both deletion actions,
and replaying remaining modifications after an individual reset. They
cover type isolation combined with slicing, distance filtering, manual
deletions, and replication. The tests check that the modified population
persists across frames and is used by live RDF. They also exercise Reset
all modifications and verify the 100 ms startup interval and the other
dropdown options. The prior desktop workflows, 37 shared Python tests,
and 10 JavaScript tests were also checked.

## 0.2.5 measurement, display filters, and partial RDF

The Mac desktop checks use mouse picks to verify both selected particle IDs,
gold highlighting, and direct and periodic distances. They exercise all
three slice axes, all four distance comparisons, a chained expression,
an invalid expression, and combining the two display filters. The A–A,
B–B, and A–B curves were compared to directly counted pairs with explicit
shell-volume normalization. Additional checks covered unequal particle
type populations and a singleton type. The application bundle includes
the revised logo. The existing FCC and BCC workflows, viewport picking,
playback, and exports also passed. The shared-code suite passed 37 Python
and 10 JavaScript tests.

## 0.2.4 trajectory workspace controls

The Mac desktop checks cover file drops and unloading, an independent
2 × 1 × 3 replication of a tilted trajectory, position offsets, particle
types and orientations, and the original-box reset. They verify that the
lower-left marker uses the current box vectors and follows camera rotations,
and that the candidate selector has room for the full triplet label.
The app bundle's PNG matches the supplied logo and has a packaged Dock icon.
The remaining desktop checks cover FCC and BCC reconstruction, hover
readouts, particle selection, playback, and export. The shared-code suite
passed 37 Python tests and 10 JavaScript tests.

## 0.2.3 organized unit-cell details

The Mac desktop checks cover the collapsible details panel, its symmetry
and lattice tables, and the fractional basis coordinates. They also
verify that switching candidate triplets updates the shown result and
that an uncalculated candidate cannot export a previous candidate's
space group. FCC and BCC reconstructed as space groups 225 and 229.
The remaining desktop checks exercised analysis plot hover, frame
controls, particle picking, synchronized playback, and export. The
shared-code suite passed 37 Python tests and 10 JavaScript tests. The
offline manual built with Sphinx warnings treated as errors.

## 0.2.2 analysis plot hover

The RDF and KMeans elbow checks exercise mouse movement over a plotted
sample and verify that the crosshair and value readout disappear when
the pointer leaves. The live RDF chart keeps its existing mouse
behavior. The Mac desktop checks also exercise the existing FCC and BCC
workflows, trajectory playback, particle picking, and exports. The
shared-code suite passed 37 Python tests and 10 JavaScript tests.
The offline manual built with Sphinx warnings treated as errors.

## UCrysPy Desktop 0.2.1 release verification

The native workflow was checked on Apple Silicon with Qt for Python 6.10.3
and VTK 9.7.3. It passed from the source checkout and from the application
extracted from the macOS ZIP.

- The built-in FCC example was checked through RDF, BOD, the elbow sweep,
  local environments, refinement, crystal class, candidate search, space
  group, and export. Searching with a reference ID and modified tolerances
  selected **Unit cell**, rendered one hull and its 12 edges, and kept the
  BOD section collapsed. The result contained 14 sites and space group 225.
  An invalid reference showed a message and kept the result controls from
  displaying an invalid cell.
- An independent BCC trajectory exercised analysis and reconstruction
  with an automatic reference. The result had I centering, 9 sites, and
  space group 229.
- The live RDF and BOD remained visible while the next calculation was
  intentionally delayed. Their labels identified the plotted frame. Playback
  and seeking preserved graph and simulation magnification. A separate
  2,197-particle trajectory displayed all 12 frames in order with both plots
  enabled. With the nominal 100 ms setting, the observed median frame
  interval was 96 ms and maximum was 125 ms.
- The Appearance popup was checked against the button and screen geometry
  at both regular and narrow window widths.
- The broader checks covered GSD and POS input, synchronized frame controls,
  particle picking and modifications, splitter sizing, theme changes, and
  PNG export. The shared-code suite passed 37 Python and 10 JavaScript
  tests. The updated offline manual built with Sphinx warnings treated
  as errors.

The source kit retains the Windows and Linux build workflows. Runtime
verification for this release was on macOS.
