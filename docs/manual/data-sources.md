[Freepine user manual](README.md)

# Use a CSV file or database

A **source** supplies rows of data. Each row gives you one **record**.
A **field** takes a value from a column in that row. You can use the
same field in several places on the label.

## Link a CSV file

Try this with [parts.csv](../../examples/parts.csv). The first row names
the columns. The next four rows describe parts.

1. Save a new label in the folder that contains `parts.csv`.
2. Open **Data** and click **Link file**.
3. Choose `parts.csv`. Check that Freepine shows four records.
4. Click **Field** and choose **PartNumber**.
5. Repeat step 4 for **Description**.

For your own CSV file, use a different heading for each column. Save it
as UTF-8 with commas between columns. If a value contains a comma,
enclose it in double quotes. You can also [link an Excel workbook](excel.md).

## Put a field on the label

1. Click **Text**. Under **Properties → Content**, replace the sample
   text with `Part Number:` and a space.
2. Click **Field** below the text and choose **PartNumber**.
3. Widen the box until you see the whole line.
4. Click the right arrow beside **Record**. The number should change
   from `PN-0001` to `PN-0002`.

For a second line, add another text box. Insert **Description** and
remove the sample text. Drag the box below the first line.
To encode the part number, [add a barcode](barcodes.md).

![The finished parts example. PartNumber supplies both text and a QR code.](images/data.png)

To skip records that lack a part number, open **Data** and turn on
**Required** for **PartNumber**. A required field can also be a field
that you use only for a check. It need not appear on the label.

## Refresh the data

After you save changes to the source, click the circular arrow beside
its name in **Data**. Check the record count and a value that changed.
In the Print dialog, use **Records → Read again**.

Keep the CSV file with the design when you move it. If a label asks
to read a network folder you do not recognize, choose **Not now**.
Check the path with the person who supplied the label.

## Read a database

Use an account with read access only to the data you need. Check the
server, database and query before you run it, even for a test.

1. In **Data**, click **SQL**. Give the source a **Name**.
2. In **Database**, select the database type.
   - For SQLite, click **Choose** and select the database file.
   - For PostgreSQL, MySQL or MariaDB, enter the server, port, database
     and user. Use **Encryption → Required, trusted certificate** to
     check the server's identity.
   - For ODBC, check the [driver requirements](../development.md#sql-sources)
     and use the connection settings from your database administrator.
3. Enter the password in **Password** if necessary. Freepine keeps it
   in the keyring on this computer. Keep passwords out of the query.
4. Replace the sample text in **Query**. For example, if the database has a table called
   `parts` with the same columns as the CSV file, try this query.

   ```sql
   SELECT PartNumber, Description, Bin
   FROM parts
   ORDER BY PartNumber
   ```

5. Set **Rows** high enough for the records you need.
6. Click **Test**, then **Show results**. Check the columns and row count.
7. Click **Add**. Choose **Field** for each column you want to use.

To change the query, click the pencil beside the source. If Freepine asks
for approval, choose **Run once** for a single run. Choose
**Always for this query** only if you expect Freepine to run it again without asking.

### Ask for a value before the query runs

For example, to select one bin, add `WHERE Bin = :bin` before `ORDER BY`.
Under **Parameters**, choose a fixed value such as `A-02` or a
[print form input](print-forms.md). For the query that supplies the records,
set **Ask** to **Once per job**.

A test uses the field's provisional value. At print time, a change to the
input runs the query again. Check the selection in **Records** again.
The editor keeps its own preview.

## Look up a value in a second file

Suppose each row of an order has a part number and a quantity. The
descriptions are in `parts.csv`. The order supplies the records.
Freepine calls it the *driving source*.

1. Link the order first. Add a field for its part number column.
2. Link `parts.csv` as the second source.
3. For this source, set **Key column** to **PartNumber**.
4. Set **Key field** to the part number field from the order.
5. Add a field for **Description** from the parts file.
6. Check an order for `PN-0002`. The description should be `Hex nut M6`.

Freepine matches the keys as text. Check leading zeros. Use **Ignore case**
if upper and lower case mean the same thing in your part numbers.
If no row matches, the description is empty. If several rows match,
Freepine uses the first. Correct duplicate keys before you print.
