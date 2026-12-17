# ADR-0002: Composite elements

- Status: Accepted
- Date: 2026-12-17
- Source: design interview, [handoff decision log](../handoff/00-decisions.md)

## Decision

Support text, images, barcodes, geometric shapes, lines, tables and nested groups. Users can move, rotate, resize, copy and delete a group as a unit while retaining access to individual children. A barcode, caption and frame can travel together. Tables have manually defined rows and columns in v1. A fixed cell can contain a variable. Automatic row repetition is deferred.
