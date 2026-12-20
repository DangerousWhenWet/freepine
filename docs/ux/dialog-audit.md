# Compact dialogs

Study #225, part of #194. [Open the study](dialogs.html) in a browser.
Use the buttons to compare A, B and the current dialog. The audit below
the study contains the original captures. Updates has no current dialog.

## Review outcome

[ADR-0044](../adr/0044-compact-dialogs.md) records the six selected layouts.
The study opens each task on the selected layout. A check mark identifies
it when comparing alternatives. The original captures remain unchanged.

Try **Print → Calibrate** to see the worked example. In **Data**, use
**Test** and **Show results** to inspect all 50 sample rows. Change Test
outcome to Empty or Failure and run Test again. The real SQL dialog at
the audit revision already lists the count and the first 20 rows. The
study demonstrates access to the rest of the returned rows.

## Method and limits

The audit covers 13 NiceGUI dialogs. It uses Qt WebEngine at 1366 × 768 and
740 × 600 CSS pixels. The captures show commit `87e8a003` with
`examples/part-label.olabel`. The proposed layouts use the editor from
`91c21dc9` in the background. The measurements below come from the rendered
cards and buttons. The recommendations are design judgments. No user
timings or preference scores were collected.

The print backend was a test double. The SQL connection and recovery entry
were examples. No credentials were entered. The two upload dialogs apply
to browser mode. The desktop app uses system pickers. The audit excludes
system windows, notifications and menus.

## Findings

| Dialog | Observation | Change to test |
| --- | --- | --- |
| New label | The 520 × 236 card fits. A single list mixes stock types. The description repeats the selected size. | Group by type. Show proportions and the size per label. Preserve the last choice. |
| Preview | The 820 px card is 80 px wider than the small window. Save PDF ends at x = 764. | Keep the close and export controls inside the window. Scale the proof. See #196. |
| Print | The 620 × 507 tape case fits. The area warning is below the proof. Calibrate is beside the printer. | Place the remedy beside the warning. Keep copies, scope and the resulting count visible together. |
| Calibration | The small card has 552 px for 688 px of content. The final action ends at y = 696. | Scroll instructions and readings separately from actions. Preserve both block and gap readings. |
| SQL | The SQLite card measures 616 × 424 at the larger size and 692 × 484 at the smaller size. | Give the query editor the remaining space. Keep Test, row limit and Add reachable. |
| Query approval | The filled action remembers permission. The choices have different lifetimes. | Emphasize Run once. Identify the exact query and destination before offering persistent permission. |
| Password | The storage explanation is secondary text. | Keep the destination and local keyring effect readable. Never echo a password in errors. |
| Remove source | The prompt lists fields that will disappear from the design. | Keep the list. Test long names and many fields. Separate removal from cancellation. |
| Save media | The 400 × 180 naming card fits both windows. | Focus the name and keep duplicate-name feedback beside it. |
| Unsaved changes | The filename is present. Discard and Save are adjacent. | Separate discard from the default action. Escape must preserve edits. |
| Recovery | Each row has a timestamp and two adjacent actions. | Keep Restore prominent. Test long lists and defer irreversible removal. |
| Open document | The upload shows zero progress before selection. | Show the accepted file type and a Choose file action first. |
| Add image | The format hint is useful. The upload uses the same small icon as Open. | Use the same file selection pattern. Keep the list of formats. |

## Original review tasks

These starting recommendations predate the review. Use both window sizes. Record where you
hesitate, which value you look for first and whether the final action matches
your intent. A and B are local to each task. Choose them independently.

| Task | Try this | Starting recommendation |
| --- | --- | --- |
| New label | Find 12 mm tape, set 64 mm length, then find a 30-up sheet. | A. The stock browser shows what is available without opening another list. Keep B as the baseline for repeat users. |
| Preview | Find the second sample. Set 300 dpi. Select all four records and locate Save PDF at 740 px. | A. A horizontal proof benefits from the extra width. Compare B for taller stock before implementation. |
| Print | Select four records and two copies. Check for eight labels. Try an unavailable printer and the unknown-area warning. | A. The count and the reason for Print anyway remain visible together. |
| Data | Switch from CSV to PostgreSQL. Locate Test and inspect the consent prompt. | A. Identify the destination before reading the query. Preserve existing parameter and driver options. |
| Confirmations | Try unsaved changes, source removal and recovery. | A. Keep the destructive action away from the ordinary exit path. |
| Updates | Start without an address. Try a manual check using the sample address. Compare success, offline and failed verification. | B. Keep preferences out of the normal check result. A helps when configuring a source for the first time. |

These are task models. Only two sample record images are available.
Resolution changes update the dot count. The study does not render new
printer dots. It omits advanced controls such as sheet start positions,
SQL parameters and calibration calculations. The proposed stock and copy
ranges are illustrative. Existing application limits still apply. No action
writes a file, starts a query, submits a job or contacts a release service.

## Shared dialog behavior

Extend the roles in [ADR-0034](../adr/0034-editor-theme.md) and the
[workspace](../adr/0035-tool-rail.md). Use one title row, a body that can
scroll and an action row outside the scroll area. Reserve 20 px around the
card where the window allows. Use 30 px controls, 13 px body text, 12 px
supporting text and the existing 4 px spacing unit. Let long messages wrap.
Keep keyboard focus visible. Restore focus to the opener. Use an explicit
button for every decision. Preserve the existing rules for persistent
prompts. A close action must never grant permission.

Test error states, long names, keyboard traversal and larger system fonts
in the running app. For Print, include sheet stock, counters, different
record counts, a missing source and a missing printer. Keep the existing
print safety checks. Test the actual PDF separately from the preview.

## Update UI handoff (#156)

Use [ADR-0030](../adr/0030-packaging-installers-and-updates.md) and the
settings and release functions in `src/open_label/updates.py`. The study
does not change the update implementation.

- Keep Check for updates accessible from the application menu even with
  automatic checks off. Show the installed version and last check when known.
- Start with automatic checks and pre-releases off. Use the existing daily
  eligibility check. A manual check does not opt the user in.
- Show a missing release address as a configuration state. Explain how
  to set it. Respect an environment override. Do not invent a default
  before #184. Use the example address only in the offline study.
- Show the available version and release notes before download. Require
  approval for download and separate approval for installation.
- Keep network activity off the UI thread. Distinguish a failed check,
  a missing platform package, a failed verification and a current version.
  On failure, do not offer installation. Keep the previous app usable.
- The core owns release selection, verification and download. Coordinate
  platform checks and the install step with the owner of #156. Gate the
  install action on all required checks, including Windows verification.
  Preserve unsaved work. Never pass a simulated success into the live app.

## Scope and sequence

Use the choices in ADR-0044 for production dialogs. Start with #196
and the reusable header, body and action row. Then apply the selected
patterns to New label, Print and calibration. Track data and secondary
prompts separately. Coordinate the update UI with #156. Review the extended print workflow with the maintainer.
