# ADR-0028: SQL sources

- Status: Accepted
- Date: 2026-12-18
- Source: decision issue #22
- Refines: [ADR-0005](0005-central-variables-and-live-sources.md),
  [ADR-0027](0027-first-data-manager.md)

## Context

ADR-0005 lets a label read data from SQL with the same field workflow as CSV. It leaves
open where credentials are stored, when a received label may run a query, and which
databases are supported. A query in a file can come from another person, so it must not
run before the user agrees.

## Decision

### Databases

- SQLite, with the Python standard library.
- PostgreSQL (psycopg) and MySQL or MariaDB (PyMySQL).
- ODBC (pyodbc), for SQL Server and other databases. The Windows installer includes it.
  On Linux it is optional, because it needs unixODBC.

### Connection and credentials

- The file stores the connection details: driver, host, port, database and user name.
  A SQLite path is stored like a CSV path: relative to the document when possible.
- The password is never stored in the file. It is kept in the system keyring
  (`keyring`). On a computer that does not have it, OpenLabel asks for it once.

### Trust

- A query in a received file does not run when the file opens. OpenLabel shows the
  server and the query and offers **Run once**, **Always for this query** and **Not
  now**. Until the query runs, the label uses provisional values (ADR-0025).
- Trust is stored on this computer only. It covers the exact connection details and
  query text: when either changes, OpenLabel asks again.
- A query that the user writes or changes in OpenLabel is trusted.

### Running a query

- One statement, in a read-only transaction. SQLite opens the file read-only.
- The statement must start with a word that reads data: SELECT, WITH, VALUES, TABLE or
  SHOW. Other statements do not reach the server.
- MySQL and MariaDB also make the whole session read-only, because DDL such as
  `CREATE TABLE` ends a transaction and runs outside it. A test against a real MariaDB
  server showed this (#142).
- A stored procedure on the server can still commit and write. Use a database user that
  can only read data.
- A time limit of 30 seconds.
- A row limit per source, chosen from a list: 100, 1,000, 10,000 (default) or 100,000.
  When the result has more rows, the source shows a problem and uses the first rows.
- Named parameters such as `:lot`. Their values are set in the Data panel and stored in
  the file. They are always passed to the database as parameters, never put into the
  query text.
- Data is read when the file opens (after trust) and with **Refresh**. There is no
  automatic polling.
- An error gives a problem on the source and provisional values, as for CSV.

### Values

- Every value becomes text. Integers and decimals keep their digits; dates and times
  become ISO text, so the date formats of ADR-0027 apply.
- A database NULL is an empty value. It is not a problem.
- A binary column cannot be used: the source shows a problem for it.

### The SQL editor

- A dialog edits a SQL source: connection details, password, the query in a small code
  editor with SQL highlighting, parameters and the row limit.
- **Test** runs the query and shows the columns, the number of rows and the first 20
  rows, or the error. Test does not change the label.

### Not in the first version

- A query builder, joins between sources, writing to the database, and asking for
  parameter values at print time.

## Consequences

- A label from another person cannot read a database without the user's consent.
- Credentials stay out of files that are shared or put in version control.
- PostgreSQL, MySQL and ODBC add dependencies. ODBC needs a system driver manager.
