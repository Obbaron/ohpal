# Changelog

All notable changes to AMPM Viewer (named AMPM Analyzer before 2.0.0) are
documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.6.2] - 2026-12-10

Open OHPAL DataHUB Setup from the viewer, once its location is set.

### Added

- **DataHUB Setup in Settings** (**General**, **DataHUB Setup**): where OHPAL
  DataHUB Setup is on this PC (**Change…**, **Clear**), kept in the settings
  file as `tools/datahub_setup`. Not set by default, and until it's set
  nothing in the viewer mentions DataHUB Setup.
- **DataHUB Setup in the File tab's sidebar**, above **Close**, with a launch
  icon: starts DataHUB Setup (as if from Explorer: it's a PyInstaller app
  too). Shown only once its location is set.
- **Open DataHUB Setup on the DataStore setup page** of a build folder with no
  BuildStarted `.dhxml`, beside the missing DHXML (DataHUB Setup copies that
  file in). Shown only once its location is set; not for a stacked build.

## [2.6.1] - 2026-12-10

The window fits the screen it opens on, and opens as you left it.

### Changed

- **Opens as you left it.** The window opens at the size and place it had
  when it was last closed, maximised or not (kept with the other settings in
  `ampm-viewer.conf`, as `window/geometry` and `window/size`). Opening a
  second window for a build from DataHUB Setup is unchanged.

### Fixed

- **The window opened bigger than the screen on a laptop** with display
  scaling (1920 x 1080 at 150 % leaves the app 1280 x 720). The first time,
  or when the size it was closed at doesn't fit the screen it opens on
  (closed on a desktop monitor, opened on a laptop), it opens at its usual
  1300 x 820, centred on the screen the mouse pointer is on, when that fits;
  otherwise maximised, with as much of 1300 x 820 as fits (at most 95 % of
  the screen) for when it's restored.

## [2.6.0] - 2026-12-09

Now named OHPAL AMPM Viewer. Builds open straight from OHPAL DataHUB Setup.
Per-part plots, the Parts view and exports are much faster on builds with
imported columns.

### Added

- **Opening a build from OHPAL DataHUB Setup.** Its **Open in AMPM Viewer**
  starts the app with the build's folder on the command line (`"OHPAL AMPM
  Viewer.exe" <build folder>`), and the build opens without the folder
  picker: on the Data tab if it has a DataStore, otherwise on the DataStore
  setup page. An AMPM Viewer already open takes the build when it has
  nothing loaded (or has that build: its window just comes forward);
  with another build open, the build opens in a new window and the work
  there is left alone.

### Changed

- **Now "OHPAL AMPM Viewer"**, like OHPAL DataHUB Setup: the program
  (`OHPAL AMPM Viewer.exe`), the Start menu and desktop shortcuts, and the
  window's title. The setup removes the old `AMPM Viewer.exe` and its
  shortcuts when it upgrades; the install folder and settings stay where they
  are. A taskbar pin of an earlier version points at the old program: unpin
  it and pin the app again.
- **Faster per-part plots, Parts view and exports on builds with imported
  columns.** A pass over every row now works out only the imported and
  calculated columns it reads (a Mean ± SD of melt pool skips the build's
  Excel imports altogether), and imported columns are matched once per part
  instead of once per row, all of a build's imports in one go. On JR299 a
  Mean ± SD plot's pass went from 2.2 s to 0.25 s; matching 16 imported
  columns to a layer went from 0.35 s to 0.02 s. The numbers are the same.

### Fixed

- **Open asked twice** whether to create a DataStore for a build without
  one. It asks once.

## [2.5.0] - 2026-11-30

The Parts view: the Data tab opens on one row per part, from every row of
the build. One Export to Excel, for the Parts table (to fill in and bring
back) or the rows. Per-part plots from every row.

### Added

- **The Parts view.** The Data tab opens on one row per part (when the build
  has parts), worked out from every row of the build: the part, the columns
  with one value per part, its rows and first / last layer, and statistics
  (mean, SD, CoV, min, max, sum, n) of any column. **Add statistic**, or
  right-click a header to change one. Text that varies within a part shows
  its most common value and share, tinted. Rows with no part are a row of
  their own, last. Sort by any column; the first and last **Layer** limit
  the layers.
  The **View** box on the toolbar switches between Parts and Layers
  (the rows of one layer, as before; **Ctrl+R**), with that view's layer
  boxes under it. The statistics are for reading: formulas, filters and plots
  use the rows. Remembered per build.
- **One Export to Excel.** The Data toolbar's **Export to Excel** writes
  either the **Parts table** or the **Rows**.
  - The Parts table is one row per part, named as the data names its parts,
    with its design name and designed box from the `.dhxml`, the laser
    parameters from the parts CSV, and every column brought in for the parts.
    Fill it in and it comes back with Add column ▸ Excel with every part
    matched. **Include summary columns** adds rows, first and last layer and
    the Parts view's statistics, from every row.
  - Rows are written a layer at a time over a layer, a range or all layers,
    onto more sheets past Excel's limit (they used to be refused), with
    Cancel.
  - The columns are a ticked list with All / None, with a preview. The
    dialog remembers its choices per build. When the file is written its
    folder opens in File Explorer with the file selected.
- **Per-part numbers kept with the build.** What a Parts view or a per-group
  plot reads is kept in the build's cache, column by column and layer by
  layer: reopening the build, changing the layers or adding a statistic
  reads nothing new, a new calculation reads only its column, and a
  cancelled pass carries on where it stopped. A layer converted again is
  read again; a rebuild starts afresh.

### Changed

- **New ▸ Excel template is New ▸ Parts table**: the same Parts table, from a
  build folder without opening it. Its parts are named as the app names them
  (the part assignment chosen for the build, else config.toml's), no longer
  by the `.dhxml`'s names, so a filled-in copy imports without remapping.
- Export to Excel's Summary (one row per key) and its "Current view" start
  are gone: the Parts table replaces the summary. Macros recorded with a
  Summary export still run it.
- **One point per group from every row.** A 2D Scatter with **One point per**
  and a Mean ± SD plot work out their numbers from every row of their layers,
  read one layer at a time in the background, instead of from the up to
  1,000,000 rows other plots sample. The plot shows how far it has got, with
  Cancel (a cancelled plot draws nothing, and offers Read again). A column
  change re-reads only plots that use that column. Calculated columns that
  aggregate across layers (a per-part mean, a filter against the build's
  mean) are worked out over all of them, as if the whole span were read at
  once.
- **Text values of a group: the most common.** A per-group plot's text colour,
  shape and label take each group's most common value (was: its first). When
  a group's rows differ, its tooltip and the status bar say so.
- Saved to the plot library, a per-group plot keeps its groups' numbers
  (plot format 2, read by this version and later; plots of rows keep
  format 1).
- The Help window's footer reads "OHPAL AMPM Viewer" and the version.

## [2.4.0] - 2026-11-27

One point per part on a 2D Scatter, with trend lines, marker shapes,
point labels and error bars on X; exports from every row; pictures
in Help.

### Added

- **Pictures in Help.** Articles can show screenshots: each in a framed band
  (drawn from the theme's colours) with its caption under it, scaled to the
  reading column and refitted as the window is resized; dark mode shows a
  dark screenshot where there is one. Click a picture to see it full size.
  Captions are found by search.
- **New articles:** *Exporting a build's data* (DataHUB Generator, step by
  step, and the parts CSV and STL from QuantAM) and *Installing and
  uninstalling* (including what to do when Windows says "Windows protected
  your PC" and offers only Don't run: Unblock the setup in its Properties).
  *Welcome*, *Opening a build* and *Excel template* gained pictures of the
  window, the landing page, the folder picker and a filled-in template.
- `just help-images <folder>` (`apps/ampm_viewer/help_images.py`) makes the
  pictures from the original screenshots: cropped, with red boxes and
  numbers in the how-to guides' style, and a redaction where a screenshot
  shows a user name. The screenshots themselves aren't kept in the
  repository.
- **2D Scatter: one point per part.** **One point per** in the New plot
  dialog draws a point for each value of a column (each part, each specimen)
  instead of each row; X and Y are a statistic of that group's rows, chosen
  beside each: mean, median, SD, CoV (%), min or max. A per-part
  measurement brought in from Excel against the mean (or CoV) melt pool of
  each part is one plot. Axes are named for what they show ("Mean of
  Meltpool", "CoV of Meltpool (%)"; a column with one value per part keeps
  its name); hover shows the group, its X and Y and the rows they are over.
- **Trend line** on 2D Scatter and Mean ± SD plots (dialog and toolbar): the
  least-squares line through the points on screen, labelled in a corner with
  its equation, R² and p (scipy's `linregress`). An editable element: font,
  size, colour, corner, what the label shows (equation, R², p, n), and the
  line's colour, width and dashes. Recorded in macros and kept with the plot.
- **Shape by** and **Label points** on 2D Scatter and Mean ± SD plots (New
  plot dialog). Shape by draws each value of a column in its own marker
  shape (disc, square, triangle...; a whole-number column from Excel is
  named without its ".0"), with a section for the shapes in the legend: under
  a text colour's names, or inside the plot beside a colour bar, so colour
  and shape can show two settings at once. Label points writes a column's
  value by each point (up to 300 points): a new **Point labels** element
  (font, size, colour, side), kept a set distance from the markers at any
  zoom. Shapes are sized to look alike. Tooltips show both columns.
- **Error bars on X** for Mean ± SD (dialog's **On X too**, or the toolbar):
  X's mean ± its error over each group's parts, of the same kind as the
  vertical bars; the view takes them in, and the hover shows X ± its error.

### Fixed

- **Export to Excel uses every row.** It went through the plots' query,
  which keeps every n-th row once a build is over 1,000,000 rows, so an
  "All layers" export of a big build (and a summary's means and CoVs) came
  from a sample. Exports now read every row, and only the columns they need
  (what they write, what their filters and calculations read). A raw export
  with more rows than an Excel sheet holds is refused with what to do
  instead, rather than failing in the writer.

## [2.3.0] - 2026-11-25

Builds exported by an older version of the DataHUB open, with only the
columns they have.

### Added

- **Builds exported by the older DataHUB open.** Their packet files have seven
  columns under older names (`Start time / us`, `x position / mm`,
  `LaserVIEW`, `MeltVIEW Melt Pool`, ...); the layout is recognised from the
  header and the columns read under their current names (`Start time`,
  `Demand X`, `LaserVIEW (mean)`, `MeltVIEW melt pool (mean)`, ...), at the
  same compact types. Only the columns a build has are offered and loaded, so
  an older build shows no blank focus, laser power, back reflection or median
  columns; the melt-pool correction works on it as on a current build. The
  build's Info page has a new **Packet data** row naming the layout. Tested on
  real older-layout files (JR265).

### Changed

- **Only Start time, Duration, Demand X and Demand Y are required** in a
  packet file (`ohpal.ampm.datastore.REQUIRED_COLUMNS`); the other known
  columns are kept when present, and `DataStore.columns` lists what the build
  has (new `DataStore.layout`). A missing required column is reported when the
  build is opened, naming both layouts.
- **A build mixing layouts is refused** (*This build mixes DataHUB exports*,
  naming a layer of each), and so are layers with different columns. The
  check reads only the header line of each layer about to be converted, and
  runs before any is (new `DataStore.check_layouts`, also called by the app's
  DataStore build), so nothing is half converted.
- **A stacked build mixing layouts is refused**: New stacked build's
  **Add step...** says so, and a stack file naming such steps doesn't open.
- A layer whose cached Parquet has other columns than the build's is rebuilt.
- "Load failed" in the status bar shows the error's own message, not the last
  line of a message over several lines.

## [2.2.1] - 2026-11-25

Imports from the parts CSV and the samples template land on the right parts
when the two number the parts differently.

### Fixed

- **Imports land on the right parts when the parts CSV and the .dhxml number
  them differently.** QuantAM keeps its own part names, so a build whose
  `Part(1)` was deleted has a CSV running `Part(2)` to `Part(16)` while its
  .dhxml numbers the same parts `1` to `15` (JR343). Matched by name, every part
  got its neighbour's values and one part none: Import from parts CSV under
  DHXML assignment, and Add from Excel of the samples template under Direct
  assignment. Both now match parts by X/Y position (new
  `ohpal.ampm.parts.match_parts_by_position`: inside a part's box, or its
  centre within 1 mm; one to one, nearest wins), with any part assignment, in
  macros too. The import message says "matched by position" and names any CSV
  part that is at no part of the build. New GUI scenario `parts_by_position`
  (checks every part's imported value against the row at its place; run on
  JR343 with DHXML and Direct assignment, and on JR299) and matcher unit tests.

## [2.2.0] - 2026-11-24

A Mean ± SD plot for measurements such as Archimedes density, axis ranges and
log scales, and toolbar group names that line up with their buttons.

### Added

- **Mean ± SD plot** (New plot ▸ Mean ± SD), for measurements made on the parts,
  such as an Archimedes density against energy density: one point per part (or
  per group) at the mean of its measurement and its repeats (Density (1), (2),
  (3)), with error bars: sample SD (n - 1, as Excel's STDEV.S), standard error,
  95% confidence interval or none, switched from the toolbar. Each part counts
  once however many rows it has; grouping by another column pools the parts that
  share it. The dialog starts on a column named like energy density, a numbered
  set of repeats (ticking one ticks the set) and `part_id`. The hover shows the
  group, mean ± error, SD and n; the Points editor sizes and shapes the markers.
  Help article "Mean ± SD plots".
- **Axis range and log scale.** An axis's editor has **Minimum** and **Maximum**
  (empty: automatic) on every 2D plot's numeric axes, and **Log scale** on 2D
  Scatter and Mean ± SD, with ticks at 1, 2, 5 x 10^k and gridlines that follow
  them. Reset view comes back to the range set. The range stays with the plot
  (never in Set as default). New unit tests `test_meansd.py` and GUI scenario
  `mean_sd_plot` (41 in all).

### Changed

- **Toolbar groups are single blocks**, each group's name centred under its
  buttons, with full-height separators between groups. Before, the names were
  drawn on a strip below the toolbar and sat a few pixels off its separators on
  Windows. The pop-out plot window has the same toolbar.

### Fixed

- **The » button** (toolbar groups that don't fit a narrow window) now opens a
  menu of the hidden groups, each under its name, with drop-down buttons as
  submenus. Before, its arrow didn't show and clicking it did nothing.
- Renaming a column now also renames it in a plot's **group by** (KDE, CoV
  summary), which kept the old name.
- The `crash_handler` GUI scenario no longer expects version 2.1.0 (it failed
  from 2.1.1 on): it checks the version's form and uses the app's own.

## [2.1.1] - 2026-11-23

A roomier toolbar with keyboard shortcuts, and Add from Excel that works on the
samples template without changing anything.

### Added

- **`just release <version>`** (and `make release VERSION=...`): the whole release in one
  command. It checks the repository, files the changelog's Unreleased entries under
  the version, writes the release notes, sets the version, runs the tests, commits,
  pushes, fast-forwards `main`, tags, then follows GitHub's installer build and offers
  to publish the draft (with the GitHub CLI). `--dry-run` shows the plan.
  `release-prep` and `release-publish` do the first and last parts alone. The
  release workflow falls back to the changelog section when there are no release
  notes.
- **Keyboard shortcuts** for the main actions: **Ctrl+B** shows or hides the side
  panel, **Alt+Down/Up** steps through the layers (grid and Layer Viewer),
  **Ctrl+Tab** / **Ctrl+PgDown** and back move between tabs, **F2** renames,
  **Ctrl+F** filters, **Ctrl+N** opens New plot, **Ctrl+E** exports, **Ctrl+0**
  resets a plot's view, **Ctrl+Shift+S** saves a screenshot, **Ctrl+O** opens,
  **Ctrl+W** closes, **Ctrl+,** opens Settings, and **Esc** in the grid clears the
  selection (Cmd on a Mac). A button's tooltip shows its shortcut; Help > Keyboard
  and mouse lists them all. The plot ones work in pop-out windows too.

### Changed

- **The toolbar is a ribbon.** Bigger icons (24 px), in groups named under them
  (*View*, *Columns*, *Filters*, *Parts*, *Clusters*, *Plots*, *Export*, *Macros* on
  the Data tab; *View*, *Show*, *Options*, *Save*, *Window* on a plot), in the main
  window and in pop-out plot windows. The Deselect button is gone: click empty space
  (or press Esc in the grid) instead.
- **Add from Excel starts on the usual choices,** so a filled-in samples template
  needs no changes: the key is a `part_id`-like column whose values the table holds
  (never one with the same value on every row, such as `build_id`), the value is the
  first column you filled in (numbers first; columns the template generated, shaded
  grey, columns the table has and ones already imported are passed over, so the next
  import starts on your next measurement), and the new column is named after it
  (numbered if the name is taken). It matches on the table column the keys cover
  best, says how many keys match on the layer shown, warns in red when none do
  (suggesting the column that holds them), and asks before adding a column that
  would be empty. The status bar then says how many rows got a value.
- **LaserVIEW (mean) starts hidden in the grid.** It is always loaded, for the
  melt-pool correction, rather than because anyone asked to see it; shown once, it
  stays shown. New GUI scenarios `excel_import_keys`, `grid_default_hidden` and
  `ribbon_shortcuts` (40 in all).

### Fixed

- **Add from Excel on the samples template gave an empty column.** The template
  writes a part as `12`, the table's `part_id` as `Part(12)`; they are now the same
  key, so a density (or anything) filled in on the template imports on `part_id`.
  Columns imported before keep working.

## [2.1.0] - 2026-11-23

A better K-distance curve for choosing DBSCAN's radii, panning in 3D, a Close that
starts afresh, and DBSCAN part assignment that is no longer redone on every rebuild.

### Added

- **K-distance curve: knee detection and slope.** The dashed eps line (the XY radius
  you entered) is gone. In its place the curve's knee is found (the Kneedle method)
  and marked with a dot and a dashed line, labelled with the radii it suggests
  (**Knee line** on the toolbar hides it). In 3D a distance on the curve stands for
  both radii, eps XY and eps Z at the ratio the plot was made with, so the label and
  the hover give both. Hovering the curve picks the nearest point, as on a scatter
  plot, and shows those radii, the share of points with k neighbours within them
  (DBSCAN's core points), the rank and the curve's slope there (mm per 1,000
  points, and against the average slope).
- **3D plots: right drag pans.** Left drag rotates and scroll zooms, as before; a
  right drag now moves the view so the scene follows the mouse (it used to zoom,
  which scroll still does). Shift + left drag pans too. 2D plots are unchanged.
  New GUI scenario `camera_3d` (36 in all).
- **File ▸ Close closes everything.** With a build or plots open, Close now closes
  the build, the Data tab and every plot (tabs, floating windows and library plots),
  leaving the app as it is when it starts. The build's plots, columns and filters
  are saved first and come back when it is reopened. A running DBSCAN or a macro
  being recorded is asked about first. With nothing open, Close goes back to the
  landing page as before. New GUI scenario `close_everything` (37 in all).

### Changed

- **DBSCAN part assignment is clustered again only when its inputs change.** A
  rebuild used to cluster again every time; now it reads the saved part ids back
  unless the layers, their data files, the parts CSV, the STL or the DBSCAN
  settings changed. The parts CSV and STL are recognised by their content, so a
  moved build folder or another drive letter keeps the result. Results saved by
  2.0.1 are still used (their record is brought up to date). The status bar shows
  "checking the saved result" while it compares.
- **Excel template: you choose where to save it.** After the build folder, a save
  window asks where the workbook goes, starting in the build folder with the
  build's name. It no longer writes to an `exports` folder inside the build. A
  folder with nothing to build from is reported before the save window.
- **Log:** DBSCAN's progress (part assignment and DBSCAN clusters) is written to the
  log as well as the status bar, one line per step. Loading a layer ("Loading
  layer 3…", "Loaded layer 3: … rows") now shows in the status bar only.
- **No "could not determine DPI" warning per plot.** On Linux without `xdpyinfo` or
  `xrandr` (WSL, Wayland), VisPy logged it for every plot, after trying both tools.
  The screen DPI is now found once per session (96, as before, when it can't be).

## [2.0.1] - 2026-11-18

Installers for Windows and macOS, and a much faster start.

### Added

- **Windows setup**, `ampm-viewer-v2.0.1-x64-setup.exe` (Inno Setup). It installs
  for the current user, without administrator rights, to
  `%LOCALAPPDATA%\Programs\AMPM Viewer`, and a new version replaces the old one in
  place. A Start-menu shortcut; a desktop shortcut if ticked; `.ampmplot` files open
  with the app if ticked (on by default); start the app at the end.
- **macOS disk image**, `ampm-viewer-v2.0.1-arm64.dmg`, for Apple silicon: drag
  AMPM Viewer to Applications. The app opens `.ampmplot` files and follows the
  system's light or dark appearance. It is not signed by Apple, so its first start
  needs System Settings > Privacy & Security > **Open Anyway** (macOS 15 and later)
  or Control-click > **Open** (macOS 14 and earlier).
- **Uninstalling tidies up.** Besides removing the app, it lists what else the app
  left, with sizes, and removes the ticked items on one OK: caches and leftovers
  (ticked: crash reports, Qt's caches, the `%TEMP%\_MEI...` folders a crashed 2.0.0
  .exe left, macOS's saved window state) and settings and recent lists (not ticked).
  Macros, saved plots and builds are always kept. Windows: Settings > Apps (a silent
  uninstall keeps everything unless given `/TIDY`). macOS: `Uninstall AMPM
  Viewer.command` on the disk image.
- **Double-click a `.ampmplot`** to open it: in the AMPM Viewer already running (a
  second start hands the file over and quits), or in a new one. A start without a
  file still opens a new window.
- `just installer` / `make installer`: builds the app, then its setup (Windows) or
  disk image (macOS), with `apps/ampm_viewer/installer/build_installer.py`.
- **GitHub releases.** Pushing a tag such as `v2.0.1` builds both installers on
  GitHub Actions (`.github/workflows/release.yml`) and attaches them to a draft
  release, with `docs/release-notes/v<version>.md` as its text.

### Changed

- **Starts much faster.** The app is a folder again, `AMPM Viewer.exe` beside an
  `_internal` folder, instead of one .exe that unpacked all of itself (about
  550 MB) to a temporary folder at every start. Measured on Linux, from launch to
  the window: 4.0 s before, 0.4 s now. `just build` makes
  `dist/ampm-viewer-v<version>-<arch>/` (and `dist/AMPM Viewer.app` on macOS).
- The program is named `AMPM Viewer.exe`, without the version, so shortcuts and
  taskbar pins survive an upgrade.
- The Data toolbar's filter buttons (Filter, Remove filter, Reset filters) come right
  after the column buttons.
- The build's names (version, architecture, folder, program) come from
  `apps/ampm_viewer/build_names.py`, shared by `app.spec` and the installer script.
- **Tests.** 35 GUI scenarios: `open_files` checks opening a `.ampmplot` from outside
  the app (handed to the running copy, or macOS's open event).

## [2.0.0] - 2026-11-17

A new application, and a new name: AMPM Analyzer is now **AMPM Viewer**. The
1.x window (Config and Analysis tabs, Plotly plot views loaded from disk) is
replaced by a new PyQt6 interface with fast VisPy plots, a data table you
shape before plotting, undo / redo, macros, a plot library for comparing
builds, stacked (stepped) builds and an in-app guide. It ships as one
self-contained `ampm-viewer-v2.0.0-x64.exe` (or `-arm64`). The `ohpal.ampm`
pipeline underneath keeps its API: it gains a few additions (listed under
*Pipeline*) and loses only the Plotly figure builders, which the app replaces.

### Added

- **New interface.** A frameless window whose tab row doubles as the title bar
  (File, Data, one tab per plot), a toolbar that changes with the tab, a side
  panel, light and dark themes, and frameless, draggable dialogs throughout.
- **Settings window** (the gear), laid out like Excel's Options: General
  (theme, kept between starts; the builds folder New and Open start in, by
  default `Builds` in the AMPM folder; clear the Recent list), Plots (the plot library folder; reset plot style
  defaults), Macros (the macro folder; clear recent macros) and Files (the
  AMPM folder, crash reports and settings, each with Open). Changes apply on
  **OK**.
- **File tab.** **New** makes a single build, a stacked build or an **Excel
  template** (one build's samples workbook, written to `<build>/exports/`);
  **Open** and **Plot library** sit beside it. The landing page lists recent
  builds and library plots with their type, status and when they were opened,
  in columns, with Favourites and search. Once a build is loaded, **Info** shows
  its properties (type, folder, layers built, size on disk, processing,
  inputs), and **Close** leads back to the landing page from any other page.
- **Stacked builds.** **New ▸ Stacked build** reads a stepped build (separate
  jobs printed one on top of another, each its own build folder) as one:
  `layer` and `Z` carry on from step to step, a `step` column says which step a
  row came from, a `Build time` column runs through every layer and step, and
  part ids take the step (`S2 Part(3)`). Kept in its own folder
  (`stacked.toml`) with its own settings and plots; one setup for every step,
  with each step's own STL, parts CSV and .dhxml.
- **DataStore setup.** Foldable groups: the build's inputs, each with
  **Browse...** to choose another (saved in `config.toml`); the layer thickness
  and all layers or a From / To range; the imported columns and their renames
  (with **All**, **None**, **Default** and **Clear renames**); and the load
  recipe: mask (STL), part assignment (Direct with a **Max distance**, DHXML, or
  DBSCAN) with a **Part filter** of the parts to keep (each listed with its X Y
  position, as `Part1 @ -10.1 1.2`), and correction (override
  the column or write a new one). Built off the UI thread with progress and a
  **Cancel** that stops after the current layer (the layers built are kept); a
  rebuild starts from a clean slate.
- **DBSCAN part assignment** is never the default. Its settings (XY radius, Z radius,
  min samples, layers per chunk and chunk overlap) are on the setup page, start
  from `config.toml` and are kept per build. It runs in the background as a separate process: the status bar shows
  which chunk it is on, and **Cancel** (or closing the app) stops it at once.
- **Side panel** in cards on a tinted background. On the Data tab with no
  column selected it shows the whole grid: rows (and how many the filters
  leave), columns, layer and filters at a glance; the filters, to edit, remove
  or clear; significant figures for every decimal column at once; and every
  column, to find, show or hide, or open. A column shows its type, a
  histogram, rows, empty cells, min, max, mean and standard deviation (distinct
  values for text) and its significant figures with an example. On a plot:
  marker buttons, size and opacity with their values, a gallery of colour
  maps, and the colour range as two handles on the colour bar, labelled with
  the values they sit at. An element's editor groups its properties in cards,
  with font and size on one row and bold, italic and alignment as buttons.
  The panel is always wide enough for its widest card, so none is cut off.
- **Data tab.** A virtualised table of one layer; column details in the side panel;
  rename, hide, remove and restore columns; calculated columns (a formula language
  with grouped aggregates such as `cov([signal]) by [part_id]`); label columns from
  if / elif / else rules; filters; a column from Excel; export to Excel.
- **DBSCAN clusters** on the Data toolbar: DBSCAN for any purpose, not only part
  assignment. Cluster on the position (XY and Z radius, layers per chunk and
  overlap), on any numeric columns (each with its own radius), or both, over
  the rows the filters keep in every built layer. It runs in the background
  with Cancel, then adds a column naming each point's cluster (`1` the
  largest, then `2`... and `noise`; rows a filter left out get none) and logs
  a summary: clusters, noise and the largest sizes. One undo step; a macro
  keeps the settings and clusters again when it runs.
- **Parts.** When parts are assigned: per-part calculations (CoV as mean, std and
  their ratio), and **Import from parts CSV**: any column of any section of the
  QuantAM parts CSV (the laser parameters are in its Scan Volume section).
- **Plots** (VisPy): 2D and 3D scatter, Layer Viewer (scrub layer by layer),
  Single Layer, Bar, Histogram, CoV Summary, Contour (filled-contour look), KDE,
  Violin and K-distance curve (for tuning DBSCAN). Hover read-outs; a toolbar and
  side panel that show only what applies to the plot, with per-plot options (equal
  axes, 3D view presets, layer steps, bins, sort, bandwidth, fill, quartile box,
  measured points, level lines, eps guide); screenshots (the camera button); plots
  popped out into their own windows and docked back. A plot queries and keeps only
  the columns it depends on (what it draws and filters on, and the inputs of
  calculated columns among them) and draws only its filter's rows, so many open
  plots stay light.
- **Editable plot elements.** Click to select (an open side panel shows the
  element at once), double-click to open the side panel on it, click empty
  plot or toolbar space to deselect; set as the default for new plots: the title (text, font, alignment),
  the axes (titles, tick labels, number of ticks and their format, the axis
  line, the gridlines), the colour bar (label, numbers, right of or below the
  plot, gap, thickness), a framed **legend box** for groups (beside the plot or
  inside a corner) and the data itself (marker, bar width and outline, line
  widths, fill opacity, level lines, colour map). Hiding the title, axes or
  legend gives their room to the plot. Labels never overlap: category names
  turn (automatically, or at a chosen angle) and thin out when crowded, and
  axis and colour-bar numbers thin out the same way.
- **Plots are kept with their build.** A build's plots (with their styling and
  filters) reopen when the build is opened again, drawn from its current data.
  Opening another build closes them; rebuilding the DataStore clears them.
- **Plot library.** **Save to plot library** freezes a plot: its look and the
  rows it draws, in one `.ampmplot` file (a Layer Viewer keeps every layer).
  **File ▸ Plot library** (or **New plot ▸ Open from the plot library…**)
  opens one beside another build's plots, or with no build open, for
  comparing builds. The library folder (default `Plots` in the AMPM folder)
  can be changed in Settings.
- **Undo / redo** of data shaping, and **macros**: record actions, save them to a
  file, check and run them on another build, recent macros one click away.
  Macros live in a **macro folder** (default `Macros` in the AMPM folder,
  changeable in Settings, for example to a shared team folder); Save and Browse
  start there and the Run menu lists its macros.
  Showing and hiding columns are recorded, and a plot's step keeps the plot
  toolbar options changed while recording. On Stop, values such as a filter's
  condition or a plot's layers can be marked **Ask when run**: the macro then
  asks for them each time, with the recorded value filled in. When a build
  lacks a column the macro reads, the issues list offers the build's columns
  to use instead for that run.
- **Help.** A searchable in-app guide of 32 articles that opens on the article for
  what you are doing (Help button or F1). It replaces `docs/APP.md`.
- **Unexpected errors** are written to a report file (version, platform,
  traceback, recent log) in `crash-reports` in the AMPM folder and
  shown in a dialog; the app keeps running. Hard crashes are recorded in
  `fatal.log` in the same folder.
- The version is shown in Help and in crash reports.
- Log window: captured console output, exportable. The log and help windows
  resize from their edges and corners.
- **Pipeline (`ohpal.ampm`).**
  - `ohpal.ampm.stacked`: several build folders read as one stepped build
    (`write_stack`, `read_stack`, `load_stack`, `StackedStore`), with `layer`,
    `Z` and a `Build time` column continued from step to step.
  - `build_mask(..., verbose=False)`: slices without printing the slicer's
    progress (the app uses it, and logs one line when the mask is ready).
  - `DataStore.cached_layers()`: the layers whose Parquet is built, from one
    directory read.
  - `DataStore.set_part_assignment(table, method="labels")`: per-point part
    ids keyed by (`layer`, `Start time`), such as a DBSCAN clustering's.
  - `ohpal.ampm.clustering`: `cluster_dbscan_chunked(..., extra_columns=)`
    clusters on other columns as well as the position (column -> radius);
    `cluster_dbscan_features` clusters on columns alone (a representative
    sample, every row labelled from it, kept within a memory budget in dense
    data); `rank_by_size` numbers clusters largest first.
  - `QuantAMParts.part_ids_by_instance()`: the `part_id` of every placed
    instance, keyed by its QuantAM instance number, so any per-instance section
    of the parts CSV lines up with the ids part assignment puts on the data.

### Changed

- **Renamed to AMPM Viewer** (was AMPM Analyzer): the window, the executable
  (`ampm-viewer-v2.0.0-x64.exe`), the `ampm-viewer` distribution and script, the
  `ampm_viewer` package and the `apps/ampm_viewer` folder.
- **One AMPM folder** for what the app keeps (its settings, `ampm-viewer.conf`;
  the default builds folder, `Builds`; the macro folder, the plot library and
  crash reports): `%APPDATA%\AMPM` on Windows,
  `~/Library/Application Support/AMPM` on macOS and `$XDG_DATA_HOME/AMPM` on
  Linux (`AMPM_DATA_DIR` overrides it).
- The version is defined once, as `__version__` in `ampm_viewer/__init__.py`;
  `pyproject.toml` reads it from there.
- The app is one self-contained executable, named with its version and
  architecture: `ampm-viewer-v2.0.0-x64.exe` or `-arm64.exe` (PyInstaller
  one-file: no `_internal` folder beside it). Its Windows file properties carry
  the app's name and version.
- The app icon is on the executable and on every window (title bar, taskbar,
  floating plots, help, log); on Windows the taskbar groups the app's windows
  under it.
- `just verify` / `make verify` import the new application.
- The `ampm-viewer` script points at `ampm_viewer:main`; the packaged app
  also accepts `--dbscan-job <job.json>` (used internally to run DBSCAN).
- `ohpal.ampm.clustering.cluster_dbscan_chunked` takes an optional
  `progress(chunk, n_chunks)` callback.
- **Tests.** The `ohpal.ampm` tests that sat in the root `tests/` folder (broken since
  the move to `ohpal.ampm`) now live in `packages/ohpal_ampm/tests`, updated to the
  current API; `just test` runs every package's tests (589 in all). The app has 34 GUI
  scenarios in `apps/ampm_viewer/tests`, run with `just test-app <build folder>`,
  several at once (pytest-xdist; the number of workers follows the machine's cores
  and memory).
- Settings are kept in `ampm-viewer.conf` in the AMPM folder (not the registry).
  `AMPM_SETTINGS_DIR` names another folder for them (the tests do).
- **Faster.** Opening a 1.6 million row build and one plot of every kind took
  37 s; it takes 13 s. Each plot opens two to five times faster (a KDE 8.9 s to
  1.7 s, a contour 5.0 s to 1.4 s, a 2D scatter 3.4 s to 1.4 s); opening a
  build 1.7 s to 0.7 s.
  - Text on plots: a glyph is drawn once per process instead of once per text,
    and the text of one plot shares one font atlas (it was a quarter of the
    time to open a plot, and each text took its own 3 MB texture).
  - Shader sources are parsed once each, not once per visual.
  - VisPy no longer looks for matplotlib on every draw of a line (it tried
    `import matplotlib` for each named colour; the built app searched for it
    every frame).
  - A legend is built once, not three times, when a plot opens.
  - Part assignment uses every core, and makes the `part_id` column directly
    from its codes (20 times faster).
  - A contour over continuous data (more than 400 distinct X or Y values)
    puts the values into 200 steps first: it was a grid as wide as the number
    of distinct values (gigabytes for a million rows).
  - KDE and violin groups are split from one array, not a Python list per
    value; colouring by a category column no longer loops over every row.
  - `import ohpal.ampm` takes 0.4 s, not 1.5 s: scikit-learn and trimesh are
    imported when first used, and the KDE no longer imports `scipy.signal`.
- **Smaller.** The executable is 183 MB, not 235 MB: `pyarrow` is no longer a
  dependency (the mask and cluster caches are read and written with Polars,
  which now needs to be 1.30 or later; caches written before still load), and
  Qt's translations and PDF module are left out.

### Removed

- `tests/test_memprof.py`: it tested `ampm.memprof`, which no longer exists.
- `ohpal.ampm.plotting` (the 1.x Plotly figure builders) and its tests, the
  Plotly example scripts (`examples/cov_summary.py`, `example_view.py`,
  `parametric.py`, `tune_eps.py`, `view_3d.py`, `view_layers.py`,
  `pipeline/04_visualize.py`) and `docs/PLOTTING.md`: plots are the app's.
- Dependencies nothing uses any more: `plotly` and `matplotlib` (and what they
  pulled in), and `PyQt6` from the headless `ohpal-ampm` (the app has its own).
  `uv.lock` and `requirements.txt` are regenerated.
- Unused imports across the packages, the app and the tests.
- Code nothing called: the controller's old config and packet helpers,
  `remove_derivation`, `colref.rename_name_set`, `icons.list_chart_icons` and
  the 53 chart icons only it listed, the side panel's `has_content_for`, the
  expression editor's `set_columns`, `plot_elements.DATA_KEYS`,
  `plotspec.SCATTER_KINDS` and the Excel export dialog's unused `key_default`.
- The 1.x interface: `ampm_analyzer/main.py` and the plot views in
  `ampm_analyzer/views/`, along with drop-in views from `%APPDATA%\AMPM\views`,
  `<project>/views` and `AMPM_VIEWS_PATH`.

### Fixed

- An error in the interface no longer closes the app without a message.
- The window no longer resizes itself. Opening a plot (and the side panel with
  it) or the File tab could make it wider than the screen, even maximised or
  full screen; it is now only ever the size you make it (800 x 520 at the
  smallest), and every tab fits that.

## [1.3.1] - 2026-06-26

Mainly a structural release: AMPM Analyzer was
extracted from a single package project into the **OHPAL** (OHP Analytics Library)
workspace: the analysis pipeline is now a standalone library (`ohpal.ampm`) that the GUI
*depends on* rather than *contains*, packaging moved to a uv workspace with a src-layout
namespace, the import system was cleaned up (no more `sys.path`), and the build, asset
loading, and developer tooling were reworked to match. The QtWebEngine dependency was
dropped. Alongside the repackaging, this release also makes project loading fast and
non-blocking, aligns the Config and Analysis form layouts, and fixes a false validation
error on the auto-discovered BuildStarted DHXML.

### Added

- **OHPAL monorepo (uv workspace).** AMPM Analyzer is now one member of the OHPAL
  workspace, alongside the pipeline and shared libraries under `apps/`, `packages/`, and
  `plugins/`. A single `uv.lock` covers the whole workspace, members install editable, and
  they resolve each other locally via `[tool.uv.sources]`. First-time setup is a single
  `uv sync --all-packages`.
- **`ohpal-ampm` as a standalone pipeline library.** The end-to-end pipeline — load, mask,
  part assignment, clustering, correction, and statistics — is split into its own
  distribution, importable as `ohpal.ampm`, with no dependency on PyQt or any GUI. It can
  now be driven headless from scripts, notebooks, and CI; the GUI is just one consumer.
- **Task runner over uv.** A `justfile` (and an updated `makefile`) expose `setup`,
  `verify`, `run`, `test`, `build`, `rebuild`, and `clean`, each wrapping the corresponding
  uv command. `verify` smoke-tests the interpreter version, the cross-package imports, and
  that the `ohpal` namespace hasn't been collapsed by a stray `__init__.py`.
- **Pinned interpreter.** A `.python-version` pins the workspace to Python 3.11, keeping
  every environment on the `cp311` wheel ABI the offline build targets.
- **READMEs** for the workspace root, the application, and the pipeline package.

### Changed

- **Faster, non-blocking project loading.** Selecting a project root now discovers its
  config, layer range, columns, and views on a background worker, streaming each step to
  the log with a progress bar, so the window stays responsive instead of freezing while a
  build is scanned.
- **Schema read without building a DataStore.** Listing the loadable columns and the
  available layer range no longer constructs a `DataStore` (which parsed the derived
  Parquet) just to configure a load. Columns come from the fixed packet-header schema;
  trusted when the saved setup matches the current version, otherwise read from a single
  `.txt` header, and the layer range is parsed straight from the packet filenames. This
  removes the main delay after picking a project.
- **Aligned config and analysis forms.** Labelled controls on the Config tab and the
  Analysis tab's *Axes* and *Settings* groups now share one aligned label/field column
  instead of ragged per-row layouts, and the X / Y spatial range inputs each take their
  own row.
- **DHXML auto-discovery prefers the newest file.** When a folder holds several
  BuildStarted `.dhxml` files, the most-recently-modified one is selected rather than the
  alphabetically-first; date-stamped names aren't zero-padded, so name order could
  otherwise pick an older build.
- **src-layout namespace packaging.** `ohpal` is now a PEP 420 native namespace package;
  each distribution ships its own subtree under `src/ohpal/` with no `__init__.py` at the
  namespace level, so libraries can share the `ohpal.*` namespace. The application moved to
  `src/ampm_analyzer/`.
- **Import system.** All `sys.path` manipulation was removed. Modules resolve through the
  installed packages instead. Pipeline imports moved from `ampm.*` to `ohpal.ampm.*`, and
  the app's view imports were corrected to package-relative form.
- **Unified entry point.** Launch funnels through a single `main()` shared by
  `python -m ampm_analyzer`, the `ampm-analyzer` script, and a thin top-level `run.py` used
  as the PyInstaller entry point. `run.py` lives outside the package so the package's
  relative imports resolve when frozen.
- **Bundled-asset loading.** The window icon now loads via `importlib.resources` from
  package data, resolving identically in an editable install, a wheel, and the frozen
  executable, replacing the previous `__file__` / `sys._MEIPASS` path logic.
- **View discovery.** Built-in views are imported relative to their package
  (`{__package__}.<name>`) rather than via a hardcoded module path so discovery survives
  both the package rename and the frozen build.
- **PyInstaller spec.** The entry script is `run.py`; built-in views and the
  lazily-imported pipeline are gathered with `collect_submodules`; assets are bundled at
  their package-relative location to match the `importlib.resources` lookup; and the dead
  bytecode-cipher lines were dropped.
- **Developer tooling moved to dependency groups.** `pytest` and `pyinstaller` moved from
  `[project.optional-dependencies]` to PEP 735 `[dependency-groups]`, keeping them out of
  the app's published metadata while `uv sync --all-packages` still installs them for
  development and builds.

### Removed

- **QtWebEngine.** The `PyQt6.QtWebEngineWidgets` / `QtWebEngineCore` / `QtWebChannel`
  stack is no longer used; dropping bundled Chromium runtime to shrink the binary.

### Fixed

- **False "BuildStarted DHXML does not exist" on load.** Config validation could reject
  a DHXML path that had been correctly auto-discovered, because a stale path saved in the
  config or the `.ampm-ui.json` sidecar was applied over the discovered one — BuildStarted
  files are date-stamped, so a path from an earlier export goes out of date. Both the load
  scan and the saved-setup restore now keep a path only if it still exists, falling back
  to the freshly-discovered file, so a valid build no longer has to be re-selected by
  hand.

## [1.3.0] - 2026-06-22

A part-assignment method driven by the machine's own part bounding boxes, two
new ways to scope what gets loaded and analyzed (a part filter and a column
picker), and looser path requirements so builds without an STL or parts CSV
can still be loaded. The Load button and input validation were reworked so
nothing is silently gated, and the window now restores its layout on launch. Under
the hood, STL slicing and direct part assignment were reworked to cut peak
memory sharply and run faster.

### Added

- **DHXML part assignment.** A new `dhxml` assignment method reads the per-part
  3D bounding boxes from the Renishaw *BuildStarted* `.dhxml` file the 500S
  writes alongside the data, and assigns each point to the box that contains
  it. Selectable from the *Method* dropdown, with a *BuildStarted DHXML* path
  on the Config tab (auto-discovered from the source/project folder). Parts
  that share a name are made unique with a `name#n` suffix, and points falling
  outside every box are labelled `noise` so the direct/DBSCAN methods can still
  catch them. Aimed at tightly-packed builds where nearest-part assignment
  bleeds across part boundaries.
- **Part filter.** A collapsible *Part filter* on the Config tab lists the
  build's parts (from the parts CSV, or the DHXML for the dhxml method) with
  tick boxes; unticking a part drops its rows. Applied *after* assignment,
  so excluding a part can't pull its rows onto a neighbor, and `noise`
  rows are always kept. Remembered per build in `.ampm-ui.json`.
- **Window state.** Window size, position, maximized/fullscreen state, and the
  config/log splitter position are saved on close and restored on next launch.

### Changed

- **Columns picker.** The *Columns* field is now a collapsible checklist
  populated from the dataset schema (probed when the source is set) instead of
  a comma-separated text box. Untick signals to skip loading them; `Demand X`/
  `Demand Y`, `Start time`, and `layer`/`Z` remain always-loaded. Still
  remembered per build.
- **STL and parts CSV are now optional.** Config generation and loading no
  longer require an STL or a QuantAM parts CSV. A build with neither — e.g. one
  using the dhxml method with masking off — now loads, with those paths left
  empty and the layer thickness entered in the GUI rather than read from the
  CSV. An *ambiguous* parts-CSV match still errors; only "none found" became
  non-fatal.
- **Load button and validation.** *Load Data* is no longer disabled based on
  inputs (reversing the 1.0.0 behavior). It stays available, runs validation
  when pressed, and reports any problems in the log — including a missing or
  failed config. Options that can't be completed are greyed out with a tooltip
  naming the file to add: masking needs an STL, `direct`/`dbscan` need a parts
  CSV, `dhxml` needs a BuildStarted DHXML, and *Assign parts* is disabled when
  no assignment file is present.
- **Constant-memory direct assignment.** `assign_nearest_part` (the direct
  method) now finds each point's nearest part with a `scipy.spatial.cKDTree`
  (`query(..., distance_upper_bound=...)`) instead of materializing a
  `(chunk x n_parts)` distance matrix. Peak memory drops from multiple GB to
  roughly constant — the per-build profile line fell from ~1.8 GB to a few
  hundred MB — and it runs faster, while preserving the per-part count and
  distance statistics and the noise / max-distance behavior. Points are
  queried in 2M-row blocks (a tunable memory/speed constant that doesn't
  affect results); `workers=1` keeps profiling deterministic.
- **Vectorized STL slicing.** The in-house `stl_stream.py` slicer is now the
  preferred slicing path (fastest), with its shapely geometry constructions
  vectorized.
- **Linear-time ring stitching.** The slice-contour stitcher replaced its
  per-segment Python tuple-to-dict with a packed-`int64` key (`(a << 32) | b`)
  plus `np.unique(..., return_inverse=True)` — the same trick the clustering
  code already used — turning the hot loop into a pure-NumPy operation and
  cutting a ~3.7 GB allocation spike by roughly an order of magnitude. A stable
  sort reproduces the old dict's per-group segment ordering, so the greedy walk
  picks exactly the same rings as before (equivalent output).
- **Cheaper cross-section union.** Building the per-layer mask polygon no longer
  calls `shapely.union_all` on every slice. Distinct part cross-sections are
  disjoint islands, yet `union_all` runs a full planar overlay regardless
  (~841 ms on a 2000-part slice just to confirm no overlaps). The mask now does
  an `STRtree` self-query for touching/overlapping parts and, in the common
  disjoint case, returns a plain `MultiPolygon` — geometrically identical and
  ~20-24x cheaper — falling back to `union_all` only for genuinely touching or
  overlapping slices.

## [1.2.0] - 2026-06-18

Build and dependency hardening, plus one user-facing addition: the MeltVIEW
melt-pool signal correction is now exposed as a toggleable parameter. The
development and offline build/runtime environments are also pinned to a single
Python version with capped, reproducible dependencies and a smaller offline
footprint.

### Added

- **MeltVIEW melt-pool correction.** The `correction` parameter is now exposed
  as a user-configurable setting, applying a correction to the MeltVIEW
  melt-pool (mean) signal from the MAIN machine.

### Changed

- **Standardized on Python 3.11.9 (64-bit).** Development, offline source
  install, and the compiled binary now target the same interpreter version as
  the offline deployment machine, so version-specific wheels
  (`cp311`/`win_amd64`) match across every environment. `requires-python`
  remains `>=3.11`.
- **Capped dependency versions.** All runtime and dev dependencies now carry
  upper bounds at the next major (e.g. `numpy>=1.24,<3`, `polars>=1.0,<2`), so
  resolves are reproducible and a future breaking major can't be pulled in
  silently. `pyarrow` is held to its current major (`<25`), as it bumps major
  frequently.
- **Slimmed trimesh to base `trimesh`.** Replaced `trimesh[easy]` with plain
  `trimesh` after confirming — by import-tracing a full app session plus the
  test suite — that the slicing path uses only mesh loading and sectioning.
  The unused native extras (`embreex`, `manifold3d`, `mapbox_earcut`,
  `vhacdx`, `pycollada`, `lxml`, `pillow`, and others) are no longer bundled,
  shrinking both the offline wheel set and the compiled binary. Slicing's real
  dependencies — `shapely`, `networkx`, `rtree` — are retained as explicit
  requirements.
- Reworded the missing-dependency guard in `masking.py` to name the packages
  the slicing path actually needs (`shapely`/`networkx`/`rtree`) and point at
  the bundled offline wheel set, instead of a `trimesh[easy]` network install
  that would dead-end on an air-gapped machine.

### Removed

- Stale trimesh-backend hidden imports (`embreex`, `manifold3d`,
  `mapbox_earcut`, `lxml`, `svg.path`, `pycollada`) from the PyInstaller spec,
  now that those packages are no longer installed.
- Unused `etc/` scratch scripts, the project's only reference to `matplotlib`
  (which was never a declared dependency).

### Fixed

- **Offline source install.** The bundled wheel set now includes the build
  backend (`setuptools`, `wheel`), so installing the project from source on an
  offline machine (`pip install --no-index --find-links`) no longer fails
  trying to fetch the backend from PyPI.

## [1.1.3] - 2026-06-13

Dense-build support: the full load → mask → assign → statistics pipeline now
runs in bounded memory, letting builds of ~750M+ rows complete on a 32 GB
machine where they previously exhausted memory. Roughly a 10x reduction in
peak memory across the pipeline.

### Added

- **Columns to load.** A *Columns* field on the Config tab loads only the
  signal columns you name (comma-separated; `all` for everything), pruned at
  Parquet-scan time. `Demand X`/`Demand Y`/`Start time` and `layer`/`Z` are
  always included. Remembered per build in `.ampm-ui.json`.
- **X / Y spatial range.** Optional inclusive `Demand X` / `Demand Y` bounds
  on the Config tab, applied at load time (one-sided bounds allowed; blank
  loads the full plate). Remembered per build, and included in the mask-cache
  key so changing the extent invalidates correctly.
- Optional memory profiler (`ampm/memprof.py`): wrap pipeline stages in
  `phase(...)` to log working-set and commit-charge readings per stage, with
  a marker when the process peak grows inside a stage. Off by default; enable
  with the `AMPM_MEMPROF` environment variable. Reads OS counters directly so
  it sees native (polars/numpy/shapely) allocations.

### Changed

- **Streaming mask application.** `apply_mask` now tests point-in-polygon in
  bounded chunks via `shapely.contains_xy` on raw coordinate arrays (no
  per-row `Point` objects), with peak memory independent of build size. New
  `apply_mask_keep` returns just the boolean keep-array for callers that
  don't need the filtered frame materialized.
- **Streaming mask cache.** `mask_cache` writes keys incrementally with a
  `ParquetWriter` (uniqueness checked per layer-run), and cached loads apply
  the keys with a sequential merge-walk over the cache file instead of a
  whole-build hash semi-join — bounding memory and running markedly faster.
  `mask_or_load` gains a `keep_fn` path that writes the cache straight from
  the keep-array.
- **Compact part assignment.** `assign_nearest_part` now emits `part_id` as a
  `pl.Enum` (4-byte codes over the part-name categories) built directly from
  the index buffer, and accumulates per-part distance statistics in a single
  pass rather than per-part full-length masks. `noise` is always a category
  when a noise label is given. The downstream power/speed attach uses a
  direct lookup instead of a left join, avoiding a full second copy of the
  frame.
- **Streaming CoV.** `compute_cov` projects to only the columns it needs
  before filtering and runs the group-by lazily with a streaming collect, so
  derived-column statistics no longer copy the full-width frame.

### Fixed

- Mask-cache writes no longer fail on Windows with `PermissionError`
  (WinError 5) when a load is immediately followed by a recompute: the cache
  file handle is now released promptly after reading metadata, and the
  atomic replace retries transient locks (antivirus, file indexer, cloud
  sync, Explorer preview) before falling back, with an actionable message if
  the file is genuinely locked.

## [1.1.2] - 2026-06-11

### Fixed

- 3D scatter no longer fails with a Plotly `ValueError` ("Invalid element(s)
  received for the 'color' property") when the selected color column contains
  nulls — e.g. coloring by a per-part statistic while some rows are
  unassigned (`noise`). Null-colored points are now excluded from the plot
  with a logged count, and an explicit error is raised if *every* sampled
  point has a null color.
- Plotting no longer requires `part_id` to exist. Hover columns are now
  best-effort across all views (3D scatter, 2D scatter, contour, and the
  layered viewer): columns missing from the data — such as `part_id` when
  part assignment is skipped at import — are omitted from the hover tooltip
  with a logged note instead of raising `KeyError`. Missing axis or color
  columns still fail loudly.

### Changed

- `stl_stream.py` docstrings reformatted to the numpy convention, with full
  `Parameters`/`Returns`/`Raises` sections added to all helpers (no behavior
  change; verified against a known build).

## [1.1.1] - 2026-06-04

### Changed

- Reverted distribution from the single self-contained executable (one-file
  PyInstaller build, introduced in 1.1.0) back to a folder build: a smaller
  executable alongside an `_internal` folder.

## [1.1.0] - 2026-06-04

### Added

- Drop-in plot views. Additional views are loaded at runtime from three
  locations, in increasing precedence: a per-user views folder, a build's
  `<project_root>/views/` folder, and the `AMPM_VIEWS_PATH` environment
  variable. Any external view may override a built-in of the same name. Works
  in the compiled executable without rebuilding. Documented in `docs/APP.md`.
- **Reload Views** button (next to the plot *Type* selector) to re-scan the
  view folders without restarting.
- The per-user views folder is created automatically on first launch.

### Changed

- Distribution is now a single self-contained executable (PyInstaller one-file
  build) instead of an executable plus a companion folder.
- Cleaned up the PyInstaller spec: removed stale hidden imports and corrected
  the bundled `ampm` module list.

## [1.0.0] - 2026-06-03

Initial release.

### Added

- Desktop GUI (PyQt6) with a Config tab (build selection, paths, parameters)
  and an Analysis tab (derived columns, plot view/axes/settings).
- End-to-end pipeline: per-layer Parquet cache, STL-based masking, part
  assignment (direct nearest-part or DBSCAN clustering), and per-part
  coefficient-of-variation statistics. Each stage is cached under
  `<source>/.cache/`.
- Pluggable, auto-discovered plot views (scatter 2D/3D, contour, KDE, bar,
  layer and single-layer viewers, CoV summary, k-distance).
- Layer range selection. Load a *From* / *To* subset instead of the whole
  build, bounded to the range detected in the source.
- Chunked direct part assignment with bounded memory for full builds (tens of
  millions of rows).
- Per-range cache files so switching between layer ranges reuses earlier work;
  parameter changes recompute only what's affected instead of erroring.
- Per-build session memory: pipeline parameters, derived-column recipes, and
  the selected plot view/axes/settings are saved beside each build in
  `.ampm-ui.json` and restored on reopen. `config.toml` is never modified.
- Last project-root folder remembered between launches.
- Progress feedback: phase-by-phase load progress and a plotting busy
  indicator.
- Input validation before loading, with **Load Data** disabled until required
  inputs are present.
- Collapsible data-source paths; **Plot** button positioned at the bottom of
  the Analysis tab.
- Dropdowns ignore the mouse wheel (scrolls the page instead of changing the
  selection).
- CLI launcher with startup retry and graceful `Ctrl+C` handling (second
  `Ctrl+C` forces quit).
- Documentation: GUI user guide (`docs/APP.md`), README, and pipeline docs.

[Unreleased]: https://github.com/Obbaron/ohpal/compare/v2.6.2...HEAD
[2.6.2]: https://github.com/Obbaron/ohpal/compare/v2.6.1...v2.6.2
[2.6.1]: https://github.com/Obbaron/ohpal/compare/v2.6.0...v2.6.1
[2.6.0]: https://github.com/Obbaron/ohpal/compare/v2.5.0...v2.6.0
[2.5.0]: https://github.com/Obbaron/ohpal/compare/v2.4.0...v2.5.0
[2.4.0]: https://github.com/Obbaron/ohpal/compare/v2.3.0...v2.4.0
[2.3.0]: https://github.com/Obbaron/ohpal/compare/v2.2.1...v2.3.0
[2.2.1]: https://github.com/Obbaron/ohpal/compare/v2.2.0...v2.2.1
[2.2.0]: https://github.com/Obbaron/ohpal/compare/v2.1.1...v2.2.0
[2.1.1]: https://github.com/Obbaron/ohpal/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/Obbaron/ohpal/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/Obbaron/ohpal/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/Obbaron/ohpal/releases/tag/v2.0.0
[1.3.1]: https://github.com/Obbaron/ampm-analysis/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/Obbaron/ampm-analysis/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Obbaron/ampm-analysis/compare/v1.1.3...v1.2.0
[1.1.3]: https://github.com/Obbaron/ampm-analysis/compare/v1.1.2...v1.1.3
[1.1.2]: https://github.com/Obbaron/ampm-analysis/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/Obbaron/ampm-analysis/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Obbaron/ampm-analysis/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Obbaron/ampm-analysis/releases/tag/v1.0.0