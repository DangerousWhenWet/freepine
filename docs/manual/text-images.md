[Freepine user manual](README.md)

# Add text and images

## Mix fixed text and a field

The [parts label](../../README.md#try-the-parts-label) uses one text box
for a bold caption and a part number. Open it and click the part number.

![Content shows a bold caption followed by the PartNumber field.](images/text.png)

Each row under **Content** adds to the same text box, in order.
The green row takes its value from a [field](data-sources.md).

1. To make your own box, click **Text**.
2. Replace the sample text with a caption. Add a space at the end
   if you want a gap before the value.
3. Click **B** beside the caption to make just that part bold.
4. Click **Field** and choose a field. If the button is unavailable,
   [add a field](data-sources.md#link-a-csv-file) in **Data** first.
5. To add a unit after the value, click **Text** under **Content**
   and enter the unit with a leading space.

Use **Typography** to set the font, size and alignment of the box.
For several rows of captions and values, try a [table](tables.md).

## Fit long names

Use the arrows beside **Record** to find a long value. Check it at the
label size you plan to print.

1. Drag a handle to enlarge the text box if you have room.
2. Turn on **Wrap lines** if the box can hold a second line.
   Turn it off for a part number that must stay on one line.
3. Turn on **Shrink to fit** and set **min** to the smallest type
   you can read on the label.

Freepine chooses the largest size that fits each record, down to your
minimum. If you still see an overflow warning, make more room or shorten
the text. Check the longest values again.

## Add a logo

1. Click **Image** and choose a PNG, JPEG or SVG file.
2. Drag the image into place. Drag a corner to resize it in proportion.
3. If you stretched the image, click **Restore aspect ratio**.
   Freepine keeps the width and adjusts the height.

For a different picture on each record, see
[Images that change with the data](images.md).

## Take a design to another computer

Click a blank part of the label. Under **Properties → Document**, select
**Include fonts in this file**. Check which fonts Freepine can save, then
press **Ctrl+S**. If Freepine leaves a font out, check the text on the
other computer before you print.
