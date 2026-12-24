[Freepine user manual](README.md)

# Add barcodes

Start with the value the scanner needs to return. In the
[parts example](../../README.md#try-the-parts-label), the text reads
`Part Number: PN-0001`. The QR code contains only `PN-0001`.

## Encode a part number

1. On a label with a [PartNumber field](data-sources.md#link-a-csv-file),
   click **Code → QR Code**.
2. Drag the code beside the text.
3. In **Properties**, find **Data**. Click **Field** and select **PartNumber**.
4. Click the × beside the original sample text to remove it.
   Only the green field should remain.
5. Use the arrows beside **Record**. Check that the text and code both
   change and that they stay clear of each other.

![The QR code uses only PartNumber. Its box includes the white border.](images/barcode.png)

For a fixed value, replace the sample text in step 3 with the value
to encode. Leave out the field. For a prefix such as `BOX-`, keep that
text before the [serial number field](serial-numbers.md).

## Choose the type

The **Code** menu offers **QR Code** and **Data Matrix**. For other
types, add a code, then change **Symbology** in **Properties**.
Use the type that the receiving system expects.

- For **Code 128**, set **Narrow bar** and **Bar height**.
  Turn on **Text** to show the value below the bars.
- For **QR Code**, set **Module** to the width of one small square.
  A higher **Error correction** setting can make the symbol larger.
- For **Data Matrix**, turn on **Allow rectangular symbols** if the
  reader accepts them and you have more width than height.

## Enter GS1 data

A GS1 application identifier tells the reader what the next value means.
For example, `10` identifies a batch or lot number.

1. Choose a GS1 type in **Symbology**. Remove the sample data.
2. Click **AI** and select the identifier for the first value.
3. Click **Text** or **Field** to supply its value.
4. Repeat for each identifier and value in the order you need.

Use the identifiers and formats your receiving system specifies.
For example, to add a lot after a product identifier, choose **AI** again,
select `10` and add your lot field.

## Check the printed size

Keep the blank border around the code clear. This border is the
**Quiet zone**. For linear barcodes, **Extra quiet zone** adds space
to the built-in margins.

The printer uses whole dots. Choose the intended printer and check the
size in **Properties** and the preview in **Print**. Try long values as
well as short ones. A longer value can need a larger symbol.

Preflight cannot tell you whether your scanner can read the printed
label. Before a large batch, check a sample with the intended scanner.
Compare the full result with the expected value, including any leading zeros.
