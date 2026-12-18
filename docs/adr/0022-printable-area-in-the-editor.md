# ADR-0022: The printable area in the editor

- Status: Accepted
- Date: 2026-12-18
- Source: issue #86 and the review of its result
- Supersedes: the "Editor" item of [ADR-0021](0021-printer-profiles.md), "Content outside the printable area"

## Context

ADR-0021 said that the canvas can shade the zones that do not print, and that the
shading is off by default. In #86 four styles were compared on a 24 mm tape label:
grey over the content, a tint under the content, a dashed line, and a tint with a
line. On the PT-D600 the margins are about 30 % of a 24 mm label. Grey over the
content was too noisy, and content in a margin looked broken rather than flagged.

## Decision

- The canvas shows the edge of the printable area as a dashed line. There is no
  shading. The line is drawn only on the sides that have a margin. Its colour differs
  from guides and snap lines.
- The line is on by default. The user can turn it off. The choice is kept on the
  machine, not in the document.
- The printable area is that of the printer chosen for the media on this machine: the
  printer used last for the media, else the system default.
- On sheets and on rolls with labels side by side, the line shows the part of the label
  that prints in every slot.
- The edges of the printable area are snap targets.
- When the printable area is not known, no line is drawn, and the printer menu says so.

## Consequences

- A user sees at once where a label will be cut off, without a setting to find.
- A dashed line is quiet enough to be on by default. Shading would not be.
- The pre-print check (ADR-0021) is unchanged. It still lists content that crosses
  the line.

## Alternatives considered

- **Shading over the content, off by default** (ADR-0021). Rejected: too noisy, and
  off by default it is rarely seen.
- **A tint under the content.** Quiet, but easy to miss. A tint with a line added
  little over the line alone.
