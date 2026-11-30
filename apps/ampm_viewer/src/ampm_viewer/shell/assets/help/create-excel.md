---
title: Parts table from a build folder
section: Getting started
order: 40
keywords: excel, parts table, template, samples, workbook, save, xlsx, create, fill in, alias, density, measurements, build folder
---
# Parts table from a build folder

Writes a build's [Parts table](help:export-excel) without opening the build:
an Excel workbook with one row per part, to fill in and bring back.

1. On the File tab, choose **New ▸ Parts table** (or the **Parts table**
   tile).
2. Pick the build's folder.
3. Choose where to save the workbook. The save window starts in the build's
   folder, named `<build name>_parts.xlsx`; save it anywhere. If a file of
   that name is already there, the save window asks before replacing it.

When it is written, its folder opens in File Explorer with the workbook
selected.

The parts are named as the app names them when the build is opened, from the
part assignment chosen for it (else its config.toml's): the parts CSV's names
for Direct and DBSCAN, the `.dhxml`'s for DHXML. So a filled-in copy imports
straight back. What goes in depends on what the folder contains:

| Found | Result |
| --- | --- |
| DHXML and parts CSV | One row per part: its `design name` and designed box from the DHXML, the laser parameters from the parts CSV. |
| DHXML only | The parts and their boxes, no laser parameters. |
| Parts CSV only | The parts and their positions (`x`, `y`) from the CSV, no boxes. The status bar says so. |
| Neither | No parts to list. You are told so. |

Columns you have already brought in for the build's parts (an alias, a
measurement) are in it too.

## Filling it in

Each row is a part. The grey columns come from the build's files: the build,
the part, its box on the plate (`x_min` to `z_max`) and its laser parameters.
`alias` (yellow) is free for a name of your own. Your measurements go in new
columns to the right.

![A filled-in template](images/excel-template.png)

1. `part_id`: the key to bring the measurements in on.
2. Your measurements, here three densities per part.

Bring them into the table with **Add column ▸ Excel**: see
[Adding a column from Excel](help:columns-excel). Three repeats like these are
what a [Mean ± SD plot](help:plot-mean-sd) averages.

With the build open, **Export to Excel ▸ Parts table** on the Data tab writes
the same table, and can add summary columns from the rows. See
[Exporting to Excel](help:export-excel).
