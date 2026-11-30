---
title: The Data tab
section: Data
order: 10
keywords: data, grid, table, layer, columns, header, select, reorder, resize, panel, sig figs, significant figures, column info, hide, show, histogram, statistics, filters, find a column
context: data
---
# The Data tab

The Data tab is where you prepare the data that plots and exports use. It
has two views: **Parts**, one row per part from every row of the build (see
[The Parts view](help:parts-view)), and **Layers**, the measured points one
layer at a time, described here. Choose one in the **View** box, near the
left of the toolbar, or switch with **Ctrl+R**.

## Moving between layers

The **Layer** box under **View** chooses the layer on screen (**Alt+Down** and
**Alt+Up** step through them). It only stops on layers that have data. Layers that were not built, or that the mask emptied,
are skipped. The status bar shows how many rows the layer has.

The table shows one layer, but the changes you make here (new columns,
filters, renames) apply to every layer and to every plot.

## Working with columns

- **Select** a column by clicking its header. Ctrl-click or Shift-click selects
  several. Clicking empty space in the grid or on the toolbar, or **Esc** in
  the grid, clears it.
- **Reorder** by dragging a header; a line shows where it will land.
- **Resize** by dragging a header's edge. A name too long for its column shows
  its end (`…ches Power`), since that is usually the part that differs.
- **Show or hide** columns from the **Show/hide columns** menu. The menu stays
  open so you can tick several. Hiding only tidies the view; the column is
  still there for formulas and plots. A few columns start hidden: Start time,
  Duration, Demand focus, layer and LaserVIEW (mean), which is always loaded
  because the melt-pool correction needs it.
- **Rename** by double-clicking a header, or select the column and use
  **Rename column**. Formulas, filters and open plots that use the column
  follow the new name.

Order, widths and hidden columns are remembered for each build.

## The side panel

Open it with the toolbar's first button. With no column selected it shows the
whole grid:

- **Grid**: how many rows show (out of how many, when filters hide some), how
  many columns show, the layer and the number of filters.
- **Filters**: each filter; click one to edit it, or its cross to remove it.
  **Add filter** and **Clear all** do what the toolbar's filter buttons do.
- **Display**: **Significant figures** for every decimal column at once.
- **Columns**: every column, with a box to show or hide it. Type in **Find a
  column** to narrow the list, click a name to open that column, or press
  **Show all**.

## Column details

Double-click any cell, or click a name in the panel's column list, to open
that column in the side panel. It shows:

- **Column**: its name (edit it to rename the column) and its type.
- **Values**: a histogram of a numeric column, with its rows, empty cells,
  min, max, mean and standard deviation; for text, the number of distinct
  values.
- **Display**: for decimal columns, **Significant figures** sets how many the
  table displays, with an example of how values will look. It changes the
  display only, never the values.

While the panel is open it follows the column you select. **All columns**
at the top goes back to the whole grid.

## What else you can do here

| To… | See |
| --- | --- |
| Add a calculated column | [Calculated columns](help:columns-calculation) |
| Tag rows with a label | [Label columns](help:columns-label) |
| Bring in values from a spreadsheet | [Adding a column from Excel](help:columns-excel) |
| Group points into clusters | [DBSCAN clusters](help:columns-dbscan) |
| Remove or restore columns | [Renaming, removing and restoring columns](help:columns-manage) |
| See one row per part | [The Parts view](help:parts-view) |
| Work per part | [Parts](help:parts) |
| Narrow the rows | [Filters](help:filters) |
| Make a plot | [Creating a plot](help:plots-create) |
| Write the data out | [Exporting to Excel](help:export-excel) |
| Repeat the steps on another build | [Macros](help:macros) |
