[Freepine user manual](README.md)

# Use Freepine from the command line

These commands work without a window. You can use them in scripts and scheduled tasks.

On Windows, use `freepine-cli` in place of `freepine`. The program is in the folder where
Freepine is installed. For an install for one user, that is
`%LOCALAPPDATA%\Programs\Freepine\freepine-cli.exe`. `Freepine.exe` opens the window, and
cannot show the results of a command.

## Write a label to a file

```sh
freepine render part-label.fpine --out labels.pdf
```

This writes a PDF with one page for each record. Each page has the size of the label. If the
file name ends with `.png`, Freepine writes PNG images instead. For more than one record, it
adds the record number to each name: `labels-1.png`, `labels-2.png`.

| Option | What it does |
| --- | --- |
| `--records "1-5,8"` | Use only these records |
| `--data FILE` | Read the records from this CSV or Excel file. It must have the columns that the label uses |
| `--set "Lot=A-17"` | Give the value of a field that the label asks for. Use it once for each field |
| `--dpi 203` | Set the resolution of the printer. The default is 300. Barcodes are aligned to its dots |
| `--skip-invalid` | Leave out records that cannot print |

The filter of the label applies, as in the Print dialog. Each record is written once, without
its copies. A record with the quantity 0 is left out.

`render` shows the next number of a counter, but does not use it up.

## Check a label

```sh
freepine validate part-label.fpine
```

This checks the label with every record, and changes nothing. It finds records that cannot
print, empty fields, text that does not fit, missing fonts, and barcodes without enough white
space. The Print dialog checks how the label is drawn only for the record that it shows. This
command checks it for all of them.

`--records`, `--data`, `--set` and `--dpi` work as above. For a field that is asked for before
each label, `--set` gives one value for all labels.

| Option | What it does |
| --- | --- |
| `--profile PT-D600` | Also check the printable area of a printer: a print queue that you calibrated on this computer, or a model with a built-in profile |
| `--format json` | Write the result as JSON |

| Exit status | Meaning |
| --- | --- |
| 0 | No problems |
| 1 | Errors: a record cannot print, or the label cannot be checked |
| 2 | The options are not correct |
| 3 | Only warnings: the Print dialog would ask for **Print anyway** |

The JSON has `status` (`clean`, `warnings` or `errors`), `records` (how many were checked),
`printing` (how many can print) and `problems`. Each problem has a `severity`, a `code` that
stays the same between versions, a `message`, the `records` it is about, and the IDs of its
`element` and `field`.

## Errors of render

| Exit status | Meaning |
| --- | --- |
| 0 | The files were written. There can be warnings, for example about an empty field |
| 1 | Nothing was written, or not everything. The message gives the reason |
| 2 | The options are not correct |

Messages go to standard error. The names of the written files go to standard output.

Freepine does not write a label with wrong data. It stops when it cannot read a data source,
or when a record cannot print, for example because a barcode cannot be encoded.

## Print a label

```sh
freepine print part-label.fpine --printer PT-D600 --records "1-5"
```

This does the same as the Print dialog. It uses the next numbers of the counters, and writes
the job to the print history of the label, so you can print it again in Freepine.

`--records`, `--data` and `--set` work as above.

| Option | What it does |
| --- | --- |
| `--printer QUEUE` | The name of the print queue. This option is necessary |
| `--copies 3` | Print each label three times. Not for a label where a field gives the quantity |
| `--numbers 10` | Print ten numbers, for a label with a counter and no data source |
| `--start 5` | Start at the fifth label of a sheet |
| `--dry-run` | Check everything, but print nothing and use no numbers |
| `--anyway` | Print also with warnings, and leave out records that cannot print |
| `--format json` | Write the result as JSON |

Where the Print dialog shows **Print anyway**, this command prints nothing, shows the problems
and stops. Start it with `--dry-run` first, read the problems, and then decide about
`--anyway`. A label with a counter always needs `--anyway` for its first print, because it has
no print history yet.

| Exit status | Meaning |
| --- | --- |
| 0 | The job was sent to the printer, or the dry run found no problems |
| 1 | An error: nothing was printed |
| 2 | The options are not correct |
| 3 | Nothing was printed, because of warnings. See `--anyway` |
| 4 | The print system did not answer. The job can still print: check the printer before you try again |

The JSON has `status` (`sent`, `dry-run`, `stopped`, `failed` or `unknown`), `labels`, `pages`,
`print_job` (the job ID of the print system), `history_job` (the ID in the print history),
`numbers` (the first and last number of each counter), `error`, and `records`, `printing` and
`problems` as in `validate`.

Exit status 0 means that the print system took the job. It does not mean that the printer
finished it.

## Labels that read a database

A query from a label file can come from another person. A command runs it only if:

- you chose **Always for this query** for it in Freepine, on this computer and with this user
  account, or
- you add `--trust-query`. Read the queries of the label first. This runs all of them, also
  after somebody changes the file, and stores nothing.

A command takes the password from the first of these that exists:

1. The environment variable `FREEPINE_DB_PASSWORD_` with the name of the source. For a source
   named "Stock 2", that is `FREEPINE_DB_PASSWORD_STOCK_2`.
2. `FREEPINE_DB_PASSWORD`, if the label has only one database connection.
3. The keyring of this computer, where Freepine saves it.

Freepine cannot stop every query that changes data. Use a database user that can only read
data.

Do not put a password in the command itself: other users of the computer can see it.

## Labels that use a network folder

This is for Windows only. A label can name a file or an image folder on a server, for example
`\\server\share\parts.xlsx`. A command reads it only if:

- the label is in the same shared folder, or
- you clicked **Allow this folder** for it in Freepine, on this computer and with this user
  account, or
- you give the file with `--data`, or
- you add `--trust-network`. This allows every network folder that the label names, and stores
  nothing.

## Limits

- **Labels that ask for a value before each label** cannot be printed or written to a file.
- **Remembered values** of the print form are not used. Give the values with `--set`.
