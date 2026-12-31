Workspace and playback
======================

The top bar holds **Upload**, frame number, species filter, view selector,
active-site count, and light/dark toggle. **Analysis controls** on the left
contains **Unit cell detection**, **Modification**, and **Live analysis**.
Drag the splitter between the sidebar and simulation viewport. On narrow
windows, the sections stack so the same controls remain available.

Files and camera
----------------

Click **Upload** or drop a GSD or POS trajectory onto the **Upload**
button. Click the adjacent **×** to unload the trajectory and clear its
analysis. The viewport uses convex-polyhedron definitions and particle
orientations embedded in GSD. A positive ``rounding_radius`` or ``sweep_radius``
draws a spheropolyhedron with offset faces and rounded edges and corners.
The viewport shows the periodic box edges. Its lower-left x, y, and z marker follows the
camera and the current box vectors, including tilted boxes. Drag to orbit,
scroll to zoom, and drag with the middle mouse button to pan. Zoom and camera orientation persist as the
trajectory advances. Use **Save image** to export the viewport as a PNG.

**Appearance** controls particle shapes, reconstructed hull opacity, and
ambient occlusion. Occlusion can be enabled independently during playback.
Colored polyhedra retain their faces when selecting or advancing frames.

Playback and live analysis
--------------------------

1. Open a multi-frame trajectory. Press **Space** in the viewport or use
   **Play (Space)**. Use the previous/next buttons or arrow keys to step.
2. Drag the frame slider and release it on the desired frame. The top frame
   field reflects the same one-based frame number. Enter a frame number at
   the top to move the slider to that position.
3. The default target interval is 100 ms. The menu also offers 250, 500,
   and 900 ms. With live analysis enabled,
   the calculations and rendering can increase the observed interval.
4. Open **Live analysis**. Enable **Live RDF**, **Live BOD**, or both.
   Set the live RDF maximum radius and the live BOD minimum and maximum
   shell radii here. Live BOD's Gaussian width is in degrees and defaults
   to 0.0°. The live RDF uses the bin count from the RDF section.
5. With both charts enabled, they share the area below the simulation.
   A single chart sits below the full-height viewport and can be reached
   by scrolling the viewport panel. The BOD sphere follows the simulation
   orientation, and scrolling over it zooms the sphere independently.
6. Use **Return to analysis** or **Esc** from the viewport to return to
   the working frame and its analysis state.

Modification
------------

Expand **Replicate simulation box** under **Modification**. Enter positive
integer repeat counts for X, Y, and Z, then click **Apply replication**.
The counts are relative to the original box and apply to analysis and
playback. For example, 2 × 1 × 3 creates six copies of the population
at that point in the modification order. **Reset replication** returns
to the original box while replaying the other active modifications.

- Open **Volume fraction** to scale each particle type independently. **1.0**
  is the original volume, and **0.5** is half volume. Linear dimensions
  are scaled by the cube root of the fraction.
- Use a type's **Color** control to choose a new color. Applying the type
  color to all particles of that type clears individual overrides for it.
- Open **Bonds** and enable **Show bonds** to display center-to-center
  bonds within the chosen distance. Use **Bond color** to change their appearance.
- Open **Select particles**, check **Enable particle picking**, then click
  a visible particle. The frontmost selected particle turns gold. A second
  click deselects it. Turning on picking during playback pauses on the
  currently visible frame.
- Choose **Color selected**, **Delete selected**, or
  **Delete all except selected**. **Reset particle edits** removes manual
  deletions and individual color changes. Changes are made in memory, so the
  source file retains its original data.
- Open **Select particles by type** and choose a species to isolate it
  immediately. **Delete selected** removes that type from the working
  population. **Delete other than selected** keeps only that type.
  **Reset type selection** removes type restrictions and type-based deletions.

Collapsing a section keeps its current settings in effect.

- Open **Measure particle distance**, enable **Pick two particles**, then
  click the two visible particles. They turn gold. The readout gives both
  particle IDs, periodic distance, and direct center-to-center distance.
- Open **Slice simulation box**, choose X, Y, or Z as the normal, and enter
  a signed offset from the box center and a full slice width. **Apply slice**
  displays the particles whose centers are inside the slab. Use **Clear
  slice** to see the full box again.
- Open **Filter by particle distance** and pick a reference. Enter a
  periodic distance condition such as ``dist < 1.5`` or
  ``0.5 <= dist <= 2``. Apply or clear the filter in the same section.
  A slice and a distance filter can be combined. Both change the working
  population used for viewing, analysis, and playback. The picked reference
  for an applied filter is tracked by particle row and replica tile. If
  that reference is absent in a frame, the filter shows an empty population.

Population modifications apply in the order they were first added. Editing
one updates it in place. An individual reset removes the corresponding tool's
modifications and reapplies the others. **Reset all modifications** restores
the current frame's original box, particle population, and appearance.
