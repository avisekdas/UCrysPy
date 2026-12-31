Structural analysis and unit cells
==================================

Open **Unit cell detection (UCrysPy)** in the analysis sidebar. The
section starts collapsed. Try the workflow with the included FCC example
before applying it to a new dataset.

Radial distribution and bond order
----------------------------------

1. Select the working frame and, if desired, a species in the top bar.
2. Set RDF bins and maximum radius. Click **Calculate RDF**. Use peaks
   and adjacent minima to choose a bond shell.
3. Set the inner and outer radii for the shell. Open **Bond-order diagram**
   and click **Plot bond directions**. Increase **Gaussian filter σ** to
   smooth the spherical histogram. The default of 0.0° shows unsmoothed
   bins. The view displays only the sphere.
4. If you need to estimate the number of bond-direction clusters, open
   **Bond clustering & elbow curve**, set the sweep range, and click
   **Calculate elbow curve**.

Hover over either plot to highlight the sample nearest the pointer's
horizontal position. The readout shows distance and g(r) for RDF, or the
number of clusters and inertia for the KMeans elbow curve.

When at least two particle types are available, open **Partial RDF** and
choose types A and B. **Calculate partial RDF** uses the RDF bins and
maximum radius above and computes A–A, B–B, and A–B for the working
frame. Choose the pair to display. A same-type RDF requires two particles
of that type. The plot uses both species even if the main viewport shows
only one through the top **Species** filter. The partial RDF respects
the working population after **Modification** tools are applied.

Local environments and symmetry
-------------------------------

1. In **Local environments**, enter a bond cluster count and an environment
   match fraction. Select **Identify environments**.
2. Inspect the ranked groups and suggested tolerances. To retain a record of
   a group, choose it and click **Download isolated coordinates**.
3. Select **Bravais lattice** to continue to **Global symmetry**. Selecting
   **Non-Bravais lattice** filters the working population to the selected
   environment and returns to the RDF and BOD controls. Recalculate them
   for that subset to choose a new bond shell.
4. In **Global symmetry**, adjust the distance and angular tolerances if
   needed, then click **Accept Bravais subset and detect class**. If the
   detected rotations are insufficient, choose an appropriate fallback
   class and calculate again.

Unit cell and basis
-------------------

1. In **Unit-cell reconstruction**, adjust site tolerances and fractional
   hull volume increase. Leave the reference field blank to try the active sites nearest the
   center, or enter an active zero-based particle ID.
2. Click **Search candidate cells**. A successful search switches the viewport
   to **Unit cell**. Choose a candidate triplet if more than one passes the
   checks. If none passes, the search shows a message in the reconstruction section.
3. The viewport shows a single unit cell and its included sites. The BOD
   displays the original working-frame population before species or environment
   filtering when you open the BOD section in the unit-cell view.
4. Click **Determine space group and basis** to open **Unit cell details** beneath
   the viewport. Scroll through the symmetry, Cartesian lattice vectors, lattice
   angles, and fractional basis coordinates. Click the **Unit cell details**
   header to collapse or reopen it.
5. Select **Download cell and site IDs** to export the chosen candidate and its
   basis as JSON.

The built-in FCC example yields a conventional F-centered cubic cell with
14 displayed lattice sites on the boundary and a space-group number of
225 at the default tolerances.

See the `UCrysPy method paper <https://www.sciencedirect.com/science/article/abs/pii/S0010465526001438>`_
for the reconstruction method.
