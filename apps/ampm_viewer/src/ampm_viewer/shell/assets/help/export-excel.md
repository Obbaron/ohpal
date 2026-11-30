---
title: Exporting to Excel
section: Data
order: 70
keywords: export, excel, xlsx, parts table, template, fill in, summary columns, rows, save, every row, all rows, layers, range, filters, sheets, too many rows, limit, explorer, columns
---
# Exporting to Excel

**Export to Excel** on the Data toolbar is the one way to get a workbook out of
the app. Under **Data**, choose what to write:

- **Parts table**: one row per part. It is the workbook to fill in and bring
  back.
- **Rows**: the measured points.

When the file is written, its folder opens in File Explorer with the file
selected.

## Parts table

One row per part, named as the data names its parts, so a filled-in copy
comes back with **Add column ▸ Excel** with every part matched (see
[Adding a column from Excel](help:columns-excel)). It has:

- `build_id`, `part_id` (the part, as in the table) and `alias` (yours);
- `design name`: the part of the BuildStarted `.dhxml` at the part's
  position, and its designed box, `x_min` to `z_max`;
- the laser parameters from the parts CSV (hatch speed and power);
- every column you have brought in for the parts, from Excel or the parts
  CSV, so an alias or a measurement you imported is in the next export too.

The columns are coloured: grey from the build's files, yellow yours (filled
in or imported), blue worked out from the rows.

**Include summary columns** adds what the rows say about each part: **Rows**,
**First layer** and **Last layer**, the columns worked out per part (a
[per-part calculation](help:parts)), and the statistics the
[Parts view](help:parts-view) shows. They are worked out from every row of the
part in the layers you choose, after the filters, as the Parts view's are.
Rows with no part are a row of their own, last.

Without summary columns nothing is read from the rows, so **Layers** and
**Filters** don't apply and the file is written at once.

## Rows

The rows themselves, in the columns you tick. Choose the layers:

- **All layers**, or **From** one layer **to** another;
- **Layer on screen**: the layer the Layers view shows (where the dialog
  starts when you open it from there).

Tick **Apply the filters** to write only the rows that pass the
[filters](help:filters). The dialog says how many rows the layers hold.

An export uses every row of its layers, read a layer at a time, so a whole
build can be written; a large one takes a while (the status bar shows how
far it has got, with **Cancel**). An Excel sheet holds 1,048,575 rows under
its header: past that, the rows carry on on more sheets, `Rows (2)`,
`Rows (3)` and so on.

## Columns and file

**Columns** lists what will be written: **All**, **None**, or tick them one
by one. The part is always written. The preview shows the first rows.

**File** starts in the build's folder, named after it (`<build>_parts.xlsx`,
`<build>_rows.xlsx`); **Browse…** to change it. The dialog remembers your
choices for each build.

## In a macro

An export is recorded as *what* to write, never *where*. When the macro runs
it asks where to save each file before it starts, and the status bar says
where it wrote them (no Explorer window). See [Macros](help:macros).

To make a Parts table from a build folder without opening the build, see
[Parts table from a build folder](help:create-excel).
