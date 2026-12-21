# Printer support

Freepine uses the installed driver through CUPS on Linux and GDI on Windows.
A printer can work without a Freepine profile. A queue in the printer list
means the operating system knows about it. Only a physical print can show
that the driver and printer produce the intended label.

## Physical results

Keep one row per model, driver, operating system and media size. Record what
the tester checked. Leave other sizes and drivers unverified.

| Printer | System and driver | Media | Evidence |
| --- | --- | --- | --- |
| Brother PT-D600 | Linux, CUPS ptouch with PT-P700 PPD | 24 mm tape | The 70 mm label measured 70 mm. Text was legible and the QR code read `PN-0001` (#14). Calibration measurements in #85. |
| Brother PT-D600 | Windows, Brother PT-D600 driver | 24 mm tape | Calibration measurements in #7. After #371 the QR code scanned, the white areas printed cleanly, and the tester found the length and position accurate (#92). No measured values were recorded for that build. |
| Sharp BP-70C36 | Windows, installed driver (version not recorded) | Letter sheet, 3 × 10 labels of 66.675 × 25.4 mm | `v0.1.0rc1` printed 29 labels on plain paper from start slot 2, with serial numbers 001 to 029 in order. The rows measured 25.4 mm (1.0 in) apart, as designed, along a 6 in ruler (#92). The distance from the page edges was not measured. |
| ILS Ultimate 4600S (cab MACH 4S/600), 600 dpi | Windows 10, vendor driver (version not recorded) | Die-cut roll, one column, 25.4 × 12.7 mm | With a 25.4 × 12.7 mm size added in the driver, one text label printed upright on one label. Without that size, the label printed turned by 90 degrees over two labels (#384). The position was not measured. The Freepine version was not recorded. |

We have no physical results for label rolls or sheets on Linux. The
[automated driver test](development.md#driver-test) checks the dots that
the Linux driver sends. The Windows test uses Microsoft Print to PDF.
Neither test measures where ink lands on the stock.

## What a profile changes

The design and media dimensions belong to the label file. A profile tells
Freepine which part of the media can print and how far to move the artwork.
A margin describes a limit. An offset moves the artwork without changing
its size.

For example, the Linux driver above reports no margins. The built-in
profile moves the artwork by −3.7 mm across the tape. The Windows profile
for the same printer needs no offset. Copying the Linux correction to
Windows would move a correctly placed label.

Freepine starts with the driver report. A built-in value overrides the
corresponding driver value. A local calibration overrides both for that
queue and media size. If the printable area is unknown, Freepine assumes
the whole label can print.

## Report another printer

Use one issue for each combination under review. Copy the form below.
A report of a successful print is useful even if the tester changed nothing.
If no printer is available, record the combination as unverified.

```text
Freepine version or commit:
Operating system and version:
Printer make and model:
Driver name and version (include the CUPS PPD nickname if available):
Resolution and driver settings:
Media type and size in mm (include sheet layout or roll columns):
Example file and record, or a design with sample data:
Current margins and offsets in mm, with the source of each value:
Expected and measured dimensions and position in mm:
Text, clipping, white areas and barcode scan result:
Warnings or errors:
Calibration readings and measured gaps in mm, if applicable:
Result after correction, if applicable:
```

Omit serial numbers, queue addresses and private label data. Check photos
and screenshots before attaching them.

### Check an available printer

**Test print** and **Print calibration label** use real media. Check the
printer and loaded stock before you use either command.

1. In the editor, open a design that matches the loaded stock.
2. Open **Print** and select the queue. Check the page size and orientation.
3. Open **Calibrate** and record any existing local corrections. Preserve
   the tester's settings. A result with local corrections applies to that setup.
4. Check the preview and resolve any warnings about the media or clipped content.
5. Print one copy. Measure the label and the position of a known feature
   from two adjacent edges. Compare the measurements with the design.
6. Check for missing text, clipped edges and stray dots. Scan any barcode
   and compare the decoded value with the source data.
7. For sheets or rolls with several columns, check the first and last
   occupied positions. Increasing error across a page suggests a size or spacing problem.

For 24 mm tape, use [the parts label](../examples/part-label-24mm.fpine)
with [parts.csv](../examples/parts.csv) in the same folder. Record 1 should
produce a 70 mm label with a QR code that reads `PN-0001`.

### Investigate a placement error

Freepine can calibrate tape and single-column rolls. For sheets and
multi-column rolls, report the measured positions directly.

1. In **Print**, choose **Calibrate** and then **Print calibration label**.
2. Hold the label as shown in the editor. At each edge, find the first
   complete block and record its scale reading.
3. Measure the gap from the media edge to that same block. Enter both
   values in millimetres. For example, a reading of 1.25 and a gap of
   1.50 put the block 0.25 mm farther from that edge than intended.
4. Review the proposed values and any warnings. If opposite edges disagree,
   check the page size, scaling and cut length before accepting an offset.
5. If the tester wants to keep the correction, choose **Save**.
   Repeat the original job and record the new measurements.

## Review a report

| Finding | Action |
| --- | --- |
| The driver gives correct output without a correction. | Add the result and issue number to the table. No profile change is necessary. |
| One queue needs an adjustment. | Record the local calibration. Check for driver settings specific to that queue. |
| The same error recurs with the same driver and media. | Check the correction on physical output before proposing a built-in value. |
| The page rotates, scales, feeds incorrectly or contains stray dots. | Check media settings and the driver output. Isolate the failure in the CUPS or Windows backend. An offset cannot correct these faults. |
| The operating system has no usable driver. | Record the gap separately. Direct printer languages such as ZPL require separate work under [ADR-0010](adr/0010-broad-printer-support-in-phases.md). |

### Add a built-in correction

1. Attach the original measurements and corrected result to the issue.
   Identify any local overrides. Check the result without those overrides
   before crediting the built-in profile.
2. Check the identity that Freepine receives. Linux uses the device model
   or PPD model and the PPD nickname. Windows uses the driver name for both.
3. In [builtin_profiles.json](../src/freepine/printing/builtin_profiles.json),
   match the platform and use narrow model and driver expressions.
   Cite the measurement issue and date in `source`.
4. Use the key from [media_key](../src/freepine/printing/profiles.py).
   Tape uses width, rolls use label dimensions and column count, and sheets
   use page dimensions. Include only measured values.
5. Check `black_only` separately. It applies to every media size for a
   matching printer and driver. On Windows it also selects 1-bit output.
6. Extend [the profile tests](../tests/printing/test_profiles.py). Check the
   intended match, a similar model or driver that must not match, another
   media size and a local override. For backend changes, add a regression
   test with a simulated device or captured, anonymised output.
7. Update the results table with the test results and remaining limits.
   Keep physical printers out of CI.

See [ADR-0021](adr/0021-printer-profiles.md) for the profile design.
