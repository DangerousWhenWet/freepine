# Licence texts for the packages

`packaging/notices.py` puts these texts in `THIRD-PARTY-NOTICES.txt` for components
whose own files do not include them. They are licence documents, not code.

| File | Text of | From |
| --- | --- | --- |
| `GPL-3.0.txt`, `LGPL-3.0.txt`, `LGPL-2.1.txt`, `MPL-2.0.txt` | The licences | Debian 12 `/usr/share/common-licenses/` |
| `bzip2.txt`, `cyrus-sasl.txt`, `fontconfig.txt`, `freetype.txt`, `harfbuzz.txt`, `krb5.txt`, `libpng.txt`, `libpq.txt`, `libuuid.txt`, `openldap.txt`, `zint.txt` | Libraries that wheels bundle | The copyright file of the Debian 12 package built from the same upstream source |
| `skia.txt` | Skia | `LICENSE` of github.com/google/skia |
| `proxy-tools.txt` | proxy_tools | `LICENSE.txt` of github.com/jtushman/proxy_tools |
| `webview2-sdk.txt` | Microsoft WebView2 SDK | `LICENSE.txt` of the NuGet package Microsoft.Web.WebView2 1.0.3856.49 |
| `microsoft-vc-runtime.txt` | Microsoft Visual C++ runtime | Written for OpenLabel: names the files and Microsoft's terms |

When a build reports a missing component or text, add the text here and the component
to `notices.py`.
