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
  (`keyring`). On a computer that does not have it, Freepine asks for it once.

### Trust

- A query in a received file does not run when the file opens. Freepine shows the
  server and the query and offers **Run once**, **Always for this query** and **Not
  now**. Until the query runs, the label uses provisional values (ADR-0025).
- Trust is stored on this computer only. It covers the exact connection details and
  query text: when either changes, Freepine asks again.
- A query that the user writes or changes in Freepine is trusted.
- For SQLite, trust covers the full paths where the file can be, and the question shows
  them. The same relative path beside another label is another file (#423). Save As in
  another folder keeps the trust.
- For ODBC, the question also shows the driver and the options (#418).

### ODBC settings (#418)

- A driver that is a file name is refused, because unixODBC would load that file.
- Only these options are allowed in a label: `Encrypt`, `TrustServerCertificate`,
  `HostNameInCertificate`, `SSLMode`, `Trusted_Connection`, `Authentication`,
  `ApplicationIntent`, `MultiSubnetFailover`, `APP`, `Port`, `Charset`, `ClientCharset`,
  `TDS_Version`, `Language` and `ReadOnly`. Others could send the password to another server
  or write files. For other settings, use a data source (DSN) of the computer.
- The saved password is for one driver and one set of options.

### The command line (#245)

- There is no question. A query runs when it is trusted on this computer, or with
  `--trust-query`, which stores nothing.
- The password comes from `FREEPINE_DB_PASSWORD_<SOURCE>`, then from `FREEPINE_DB_PASSWORD`
  when the label has only one connection, then from the keyring. One password never goes to
  two connections by itself.

### Running a query

- One statement, in a read-only transaction. SQLite opens the file read-only.
- The server must enforce the rule of one statement, because Freepine cannot read every SQL
  dialect. PostgreSQL gets the query as a prepared statement, which refuses a second
  statement (#416). PyMySQL does not switch on multiple statements.
- MySQL and MariaDB: a query with `INTO … OUTFILE` or `INTO … DUMPFILE` is refused, also when
  the words are in a string or a comment. These write files on the server, also in a read-only
  transaction (#420).
- ODBC has no protection that Freepine can rely on. The read-only setting is a hint that a
  driver can ignore, and SQL Server needs no `;` between statements (#417). This is not yet
  tested with SQL Server.
- The question before a query runs promises nothing for a server. It says that the query can do
  what the database user can do, and recommends a user that can only read data.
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
