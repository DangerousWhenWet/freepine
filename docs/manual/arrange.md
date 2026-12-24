[Freepine user manual](README.md)

# Arrange the label

Click an element to select it. Hold **Shift** and click another element
to add it to the selection. A second **Shift**-click removes it.
Press **Ctrl+Z** to undo a change or **Ctrl+Shift+Z** to redo it.

## Position an element

- Drag the element to move it. Use the arrow keys for small adjustments.
  Hold **Shift** to move ten steps at a time.
- For an exact position, enter **X** and **Y** in **Properties**.
  The rulers start at the top left of the label.
- Drag the round handle above the selection to rotate it.
  You can also enter an angle in **Rotation**.

Drag a guide from a ruler onto the label. With **Snap** on, edges
snap to guides, other elements and the label. Hold **Alt** while
moving an element to pause snapping. Drag a guide back to the ruler
to remove it.

## Line up several items

Start with the [parts example](../../README.md#try-the-parts-label).
Drag the description a little to the right.

1. Select the part number. Hold **Shift** and click the description.
2. Click **Arrange → Align left**. Both boxes now start at the left
   edge of the selection.
3. Press **Ctrl+G** to group them. Drag the group to move both boxes.

To center one element on the label, select it outside a group.
Choose **Arrange → Align centers** for horizontal centering.
Choose **Align middles** for vertical centering.

To make equal gaps, select at least three elements. Choose
**Distribute horizontally** or **Distribute vertically** under **Arrange**.
The two outer elements stay in place.

Double-click a group to edit its contents. Click outside to leave it.
To separate the elements, select the group and press **Ctrl+Shift+G**.

## Select an element behind another

Open **Layers** and click the row you want. The front element is first.
If several rows look alike, give each element a **Name** in **Properties**.

![Layers lists the barcode and the two text boxes in the parts example.](images/layers.png)

Drag a row to change the order. You can also choose **Arrange → Bring to front**
or **Send to back**. For example, send a filled rectangle behind the text
to make a background.

## Lock, hide or leave out an element

| What you need | What to do |
| --- | --- |
| Keep a logo in place. | Click its padlock in **Layers**. You can still select it there and edit its properties. |
| See what is behind the logo. | Click the eye in **Layers**. This hides it only while editing. Click **Show all** to restore hidden elements. |
| Use a shape as a guide only. | Turn on **Do not print** in **Properties**. Freepine leaves it out of the preview, PDF and print job. |
| Print a mark only for certain records. | Enter a condition in [Print when](expressions.md). |

Check **Preview / PDF** to see which elements will appear on the current record.
