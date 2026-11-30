---
title: The Parts view
section: Data
order: 11
keywords: parts view, per part, one row per part, summary, statistics, statistic, mean, sd, cov, min, max, sum, rows, layers, from, to, range, sort, unassigned, no part, noise, varies, most common, cache, rows view, switch
context: data.parts
---
# The Parts view

The Data tab has two views of the same data. **Parts** shows one row per
part, worked out from every row of the build. **Layers** shows the measured
points of one layer, as the grid always has. Choose one in the **View**
box, near the left of the toolbar, or switch with **Ctrl+R**. Under it, **Layer**
has the view's layers: one layer in the Layers view, the first and last
here.

A build with a part assignment opens in the Parts view. Without one, the
Parts choice is greyed out; see [Setting up the DataStore](help:datastore-setup).

## What a part's row shows

From left to right:

- **The part**, then every column that has one value per part: values
  imported from Excel or the parts CSV, a
  [per-part calculation](help:parts), a stacked build's step.
- **Rows**: how many rows the part has (after the filters), and its
  **First layer** and **Last layer**. A part with too many or too few rows,
  or one that spans more layers than its neighbours, shows up here.
- **Statistics**: one column for each column and statistic, such as
  `MeltVIEW melt pool (mean) · mean`. To start with, there is the mean of
  each signal, and the min and max of Demand X, Demand Y and Z (hidden: tick
  them in **Show/hide columns**).
- **Text columns that vary within a part** show their most common value, its
  share of the part's rows, and how many other values there are:
  `Meander (92%) +1`. These cells are tinted; hover for the details.

Rows that have no part (and DBSCAN's "noise") are a row of their own, at the
bottom whatever the order, so the rows add up to the build.

## The numbers come from every row

Each statistic is worked out over every row of the part, in every layer,
that the filters keep. A part's mean is the sum of its values over the number
of them, not an average of layer means. Statistics use finite values: empty
cells, NaN and infinities are left out.

Statistic columns are for reading. Formulas, filters and plots always use the
rows. To calculate with a per-part value, make it a column of the rows, for
example with **Parts ▸ Per-part calculation**.

A calculation that aggregates across layers (a per-part mean, a label that
compares a row with its part's mean, a filter against the build's mean) is
worked out over all of them first, as if the whole build were read at once.
Median, first, last and number of distinct values can't be worked out that
way: a column made with one of them is left blank, and the status line says
why.

## Reading the build

The first time, the view reads the build one layer at a time in the
background; the line above the table shows how far it has got, with
**Cancel**. What it reads is kept with the build, column by column. Opening
the build again, changing the layers, or adding a statistic reads nothing
new. A new calculation reads only its own column. Cancelled? **Read again**
carries on from the layers already read.

Converting a layer again reads that layer again. Rebuilding the DataStore
starts afresh.

## Statistics

- **Add statistic** on the toolbar: choose a column and tick the statistics
  to add (n, mean, SD, CoV %, min, max, sum).
- Right-click a statistic's header to change its statistic, add another of
  the same column, or remove it.
- A calculated column you add later gets its mean.

## Layers, sorting, columns

- The two **Layer** boxes under **View** (first and last) limit the view to
  a range of layers (leave out the base or the supports). Setting them back
  to the build's first and last layer shows the whole build again.
- Click a header to sort by it; click again for the other way. Right-click
  and choose **Back to parts order** for the parts' own order
  (Part(2) before Part(10)).
- **Show/hide columns** shows or hides any column of the view. Hiding a
  column here doesn't hide it in the Layers view.

The view, the statistics, the range, widths, hidden columns and the sort are
remembered for each build.

## What works in both views

Filters, new columns (calculations, labels, Excel), the **Parts** menu,
plots, export and macros work as in the Layers view; the Parts view shows the
result. Renaming, removing and DBSCAN clusters are in the Layers view.
