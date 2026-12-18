# Vendored JavaScript

| Library | Version | Licence | Source |
| --- | --- | --- | --- |
| Konva | 10.14.0 | MIT (`konva/LICENSE`) | `lib/*.js` from <https://registry.npmjs.org/konva/-/konva-10.14.0.tgz> |

The Konva tarball integrity is
`sha512-D7ap6uop/JQ2HEPUK2MvQB8oky+YPknzE7RbsTNGIz/PSV+2S8Hba3R8Z/sU7VujOqdd3jc2WucfHTfGsztnPQ==`,
as published in the npm registry. The `.d.ts` files are left out. There is no build step
(ADR-0012).

To update: download the new tarball, check its integrity against
`https://registry.npmjs.org/konva/<version>`, replace `konva/` with its `lib/*.js` and
`LICENSE`, and update this table.
