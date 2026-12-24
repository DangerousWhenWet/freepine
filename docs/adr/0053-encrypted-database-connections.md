# ADR-0053: Encrypted database connections

- Status: Accepted
- Date: 2026-12-23
- Source: #421
- Refines: [ADR-0028](0028-sql-sources.md)

## Context

A PostgreSQL or MySQL source had no encryption setting. The drivers used TLS when the server
offered it, and did not check the certificate. Somebody on the network could switch the
encryption off, read the data, or pose as the server.

Many servers on a local network have no certificate, or one that they made themselves. A
strict default would stop those labels.

## Decision

A PostgreSQL or MySQL source has one of these settings:

| Setting | In the file | Encrypted | Certificate and server name |
| --- | --- | --- | --- |
| Off | `off` | No | Not checked |
| When the server offers it (default) | left out | If possible | Not checked |
| Required, any certificate | `required` | Always | Not checked |
| Required, trusted certificate | `verified` | Always | Checked |

- "Any certificate" protects against somebody who only listens. "Trusted certificate" also
  protects against a false server.
- A trusted certificate comes from an authority that the system trusts. On Windows, these are
  the root certificates of Windows. On Linux, it is the certificate file of the distribution,
  or the file in `SSL_CERT_FILE`. To use a private authority, install its certificate in the
  system. The label has no path to a certificate: that path could lead to a server (#419).
- Python 3.13 refuses private authorities that do not mark their certificate strictly. This
  extra check is off, as in libpq.
- The setting is part of the trust in a query. When a label changes it, Freepine asks again,
  and the question shows the setting. Earlier answers for labels without it stay valid.
- ODBC drivers have their own options, for example `Encrypt` and `TrustServerCertificate`.
  The setting does not apply to them.

## Consequences

- Existing labels work as before. A user who needs protection must choose it.
- Client certificates are not supported.

## Alternatives considered

- **Required by default.** Safer, but it stops labels with local servers without TLS.
- **One "Required" setting that always checks the certificate.** Then a server with its own
  certificate could not be required to encrypt.
