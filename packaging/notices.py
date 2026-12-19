"""Third-party notices for the packaged program (ADR-0030, issue #182).

The PyInstaller spec calls `write()` with every file it puts in the package. Each file
is traced to the component it comes from:

- OpenLabel's own files, and the parts of them that come from others (APP_PARTS);
- a Python distribution, through the RECORD file of its installed metadata;
- Python itself: the interpreter and the standard library;
- a library that a wheel bundles in its `<name>.libs` folder (VENDORED);
- a known file without Python metadata, such as the Microsoft runtime DLLs (EXTRA);
- on Linux, a Debian package, through dpkg and its copyright file.

The result is THIRD-PARTY-NOTICES.txt, with the licence texts. `write()` stops the build
when a file has no component, when a component has no licence text, or when a
component's only licence is the GPL.

Stdlib only: the spec runs it inside PyInstaller.
"""

from __future__ import annotations

import fnmatch
import functools
import platform
import re
import subprocess
import sys
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LICENSES = HERE / "licenses"
TITLE = "THIRD-PARTY-NOTICES.txt"

# PyInstaller TOC types that are not files from somewhere else.
SKIPPED_TYPES = {"SYMLINK", "DEPENDENCY", "OPTION", "SPLASH"}
# Licence-like files in a distribution's metadata folder.
LICENCE_FILE = re.compile(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS|COPYRIGHT)", re.IGNORECASE)
# The libraries of a wheel's .libs folder carry a hash: libpq-2d6290c1.so.5.18 (Linux,
# auditwheel), libpq-e09bc336009703346a155214d71a699c.dll (Windows, delvewheel).
HASHED = re.compile(r"^(?P<stem>.+?)-[0-9a-f]{8,}(?=\.)")


@dataclass
class Component:
    name: str
    version: str = ""
    licence: str = ""
    url: str = ""
    source: str = ""  # where the source code is, for LGPL and MPL components
    texts: list[tuple[str, str]] = field(default_factory=list)  # (title, text)
    files: set[str] = field(default_factory=set)  # paths in the package
    note: str = ""
    gpl_exception: bool = False  # GPL with an exception that allows this use
    # Debian copyright files list the licence of every file, also of files that are not
    # in the library (build scripts, tests). Only DEBIAN_DENIED is checked for them.
    check_gpl: bool = True


@dataclass(frozen=True)
class Known:
    """A component found by file name. `texts` are files in packaging/licenses/."""

    name: str
    patterns: tuple[str, ...]
    licence: str
    url: str
    texts: tuple[str, ...]
    note: str = ""
    source: str = ""


# Parts of OpenLabel's own package that come from others: (path prefix, component).
APP_PARTS = (
    (
        "open_label/canvas/vendor/konva/",
        Known("Konva", (), "MIT", "https://konvajs.org/", ()),
        "src/open_label/canvas/vendor/konva/LICENSE",
    ),
    (
        "open_label/fonts/noto-sans/",
        Known("Noto Sans", (), "OFL-1.1", "https://notofonts.github.io/", ()),
        "src/open_label/fonts/noto-sans/OFL.txt",
    ),
)

# Libraries that wheels bundle in their .libs folder, by name without the hash.
VENDORED = (
    Known("bzip2", ("libbz2*",), "bzip2-1.0.6", "https://sourceware.org/bzip2/", ("bzip2.txt",)),
    Known(
        "Fontconfig",
        ("libfontconfig*",),
        "MIT",
        "https://www.freedesktop.org/wiki/Software/fontconfig/",
        ("fontconfig.txt",),
    ),
    Known(
        "FreeType",
        ("libfreetype*",),
        "FTL OR GPL-2.0-or-later",
        "https://freetype.org/",
        ("freetype.txt",),
        note="Used under the FreeType License (FTL).",
    ),
    Known("libpng", ("libpng*",), "libpng-2.0", "http://www.libpng.org/", ("libpng.txt",)),
    Known(
        "libuuid (util-linux)",
        ("libuuid*",),
        "BSD-3-Clause",
        "https://github.com/util-linux/util-linux",
        ("libuuid.txt",),
    ),
    Known(
        "PostgreSQL libpq",
        ("libpq*",),
        "PostgreSQL",
        "https://www.postgresql.org/",
        ("libpq.txt",),
    ),
    Known(
        "MIT Kerberos",
        ("libgssapi_krb5*", "libk5crypto*", "libkrb5*", "libkrb5support*", "libcom_err*"),
        "MIT AND BSD-3-Clause",
        "https://web.mit.edu/kerberos/",
        ("krb5.txt",),
    ),
    Known(
        "OpenSSL",
        ("libssl*", "libcrypto*"),
        "Apache-2.0",
        "https://www.openssl.org/",
        ("../../LICENSE",),
    ),
    Known(
        "Cyrus SASL",
        ("libsasl2*",),
        "BSD-Attribution-HPND-disclaimer",
        "https://www.cyrusimap.org/sasl/",
        ("cyrus-sasl.txt",),
    ),
    Known(
        "OpenLDAP",
        ("liblber*", "libldap*"),
        "OLDAP-2.8",
        "https://www.openldap.org/",
        ("openldap.txt",),
    ),
    Known(
        "libxcrypt",
        ("libcrypt*",),
        "LGPL-2.1-or-later",
        "https://github.com/besser82/libxcrypt",
        ("LGPL-2.1.txt",),
        source="https://github.com/besser82/libxcrypt/releases",
    ),
    Known(
        "keyutils",
        ("libkeyutils*",),
        "LGPL-2.1-or-later",
        "https://people.redhat.com/~dhowells/keyutils/",
        ("LGPL-2.1.txt",),
        source="https://git.kernel.org/pub/scm/linux/kernel/git/dhowells/keyutils.git",
    ),
)

# Files without Python metadata that are not vendored by a wheel.
EXTRA = (
    Known(
        "Microsoft Visual C++ runtime",
        (
            "msvcp140*.dll",
            "vcruntime140*.dll",
            "concrt140.dll",
            "vccorlib140.dll",
            "ucrtbase.dll",
            "api-ms-win-*.dll",
        ),
        "Microsoft Visual Studio redistributable terms",
        "https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist",
        ("microsoft-vc-runtime.txt",),
    ),
)

# Python distributions whose wheels bundle code from others without its licence text.
DIST_EXTRA = {
    "skia-python": Known("Skia", (), "BSD-3-Clause", "https://skia.org/", ("skia.txt",)),
    "zint-bindings": Known("Zint", (), "BSD-3-Clause", "https://www.zint.org.uk/", ("zint.txt",)),
    "uharfbuzz": Known(
        "HarfBuzz", (), "MIT-Modern-Variant", "https://harfbuzz.github.io/", ("harfbuzz.txt",)
    ),
    "pywebview": Known(
        "Microsoft WebView2 SDK",
        (),
        "BSD-3-Clause",
        "https://www.nuget.org/packages/Microsoft.Web.WebView2",
        ("webview2-sdk.txt",),
        note="Microsoft.Web.WebView2.Core.dll and Microsoft.Web.WebView2.WinForms.dll.",
    ),
}

# Licence texts for distributions that ship none.
DIST_TEXTS = {
    "proxy_tools": ("proxy-tools.txt",),
    "PySide6_Essentials": ("LGPL-3.0.txt", "GPL-3.0.txt"),
    "PySide6_Addons": ("LGPL-3.0.txt", "GPL-3.0.txt"),
    "PySide6_WebEngine": ("LGPL-3.0.txt", "GPL-3.0.txt"),
    "PySide6_Pdf": ("LGPL-3.0.txt", "GPL-3.0.txt"),
    "shiboken6": ("LGPL-3.0.txt", "GPL-3.0.txt"),
}
QT_DISTS = {"PySide6", "PySide6_Essentials", "PySide6_Addons", "PySide6_WebEngine", "PySide6_Pdf"}
QT_DISTS |= {"shiboken6"}
QT_NOTE = (
    "Qt WebEngine contains Chromium and other third-party code. Their licences are listed "
    "at https://doc.qt.io/qt-6/licenses-used-in-qt.html and are shown at chrome://credits "
    "in Qt WebEngine."
)
# Build tools whose licences allow some of their files in a program. PyInstaller
# (COPYING.txt): the bootloader and its related files (GPL with the bootloader
# exception), the run-time hooks and modules (Apache-2.0). pyinstaller-hooks-contrib:
# the run-time hooks (Apache-2.0). Their other files must not be in the package.
EMBEDDED = {
    "pyinstaller": (
        (
            "PyInstaller/bootloader/",
            "PyInstaller/loader/",
            "PyInstaller/hooks/rthooks/",
            "PyInstaller/fake-modules/",
        ),
        "PyInstaller bootloader and run-time files",
        "GPL-2.0-or-later WITH Bootloader-exception; run-time hooks: Apache-2.0",
        "Only the bootloader (the program file that starts OpenLabel), its loader modules "
        "and the run-time hooks. The bootloader exception allows this use.",
    ),
    "pyinstaller-hooks-contrib": (
        ("_pyinstaller_hooks_contrib/rthooks/",),
        "PyInstaller run-time hooks (pyinstaller-hooks-contrib)",
        "Apache-2.0",
        "Only the run-time hooks, which are under the Apache License 2.0.",
    ),
}
WINDOWS_NOTE = (
    "The Windows installer also contains Microsoft's WebView2 Runtime bootstrapper",
    "(MicrosoftEdgeWebview2Setup.exe). It runs only when the WebView2 Runtime is missing,",
    "installs the runtime from Microsoft under Microsoft's terms, and is then deleted:",
    "https://developer.microsoft.com/microsoft-edge/webview2/",
    "",
)
# Debian packages that are GPL without an exception for this use.
DEBIAN_DENIED = {"libreadline8", "libreadline8t64"}
WEAK_COPYLEFT = re.compile(r"LGPL|Lesser|Library General|MPL|Mozilla", re.IGNORECASE)


class NoticeError(Exception):
    pass


def gpl_only(licence: str) -> bool:
    """True when every alternative of the licence is GPL (not LGPL)."""
    alternatives = [a.strip(" ()") for a in re.split(r"\bOR\b", licence) if a.strip(" ()")]
    if not alternatives:
        return False
    strong = re.compile(r"(?<![L])GPL|General Public License", re.IGNORECASE)
    weak = re.compile(r"LGPL|Lesser|Library", re.IGNORECASE)
    return all(strong.search(a) and not weak.search(a) for a in alternatives)


def distribution_licence(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    if expression := meta.get("License-Expression"):
        return expression.strip()
    text = (meta.get("License") or "").strip()
    classifiers = [
        c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")
    ]
    if text and "\n" not in text and len(text) <= 60:
        return text
    if classifiers:
        return " AND ".join(classifiers)
    return text.splitlines()[0] if text else ""


def distribution_url(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    urls = {}
    for entry in meta.get_all("Project-URL") or []:
        label, _, url = entry.partition(",")
        urls[label.strip().lower()] = url.strip()
    for label in ("homepage", "home", "source", "source code", "repository", "github"):
        if label in urls:
            return urls[label]
    return meta.get("Home-page") or next(iter(urls.values()), "")


def distribution_texts(dist: metadata.Distribution) -> list[tuple[str, str]]:
    """The licence files in the distribution's metadata folder."""
    texts, seen = [], set()
    for path in dist.files or []:
        parts = path.parts
        if not parts or not parts[0].endswith(".dist-info"):
            continue
        inner = "/".join(parts[1:])
        if inner.startswith("licenses/") or (len(parts) == 2 and LICENCE_FILE.search(parts[1])):
            if inner in seen:
                continue
            seen.add(inner)
            text = dist.read_text(inner)
            if text and text.strip():
                texts.append((inner.removeprefix("licenses/"), text))
    return texts


def licence_file(name: str) -> tuple[str, str]:
    path = (LICENSES / name).resolve()
    if not path.is_file():
        raise NoticeError(f"licence text {path.relative_to(ROOT)} is missing")
    return path.name, path.read_text(encoding="utf-8")


def debian_package(path: str) -> tuple[str, str, str] | None:
    """(package, source package, source version) of a file, or None."""
    try:
        found = subprocess.run(
            ["dpkg-query", "-S", path], capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    package = found.split(":", 1)[0].strip()
    shown = subprocess.run(
        ["dpkg-query", "-W", "-f=${source:Package}\t${source:Version}", package],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    source, _, version = shown.partition("\t")
    return package, source, version


def debian_licences(copyright: str) -> list[str]:
    """The licence names of a machine-readable Debian copyright file."""
    names = []
    for line in copyright.splitlines():
        if line.startswith("License:") and (name := line[8:].strip()):
            names.append(name)
    return names


@functools.cache
def owners() -> dict[str, tuple[metadata.Distribution, str]]:
    """Each installed file: its distribution, and its path in the distribution."""
    found = {}
    for dist in metadata.distributions():
        for file in dist.files or []:
            where = str(Path(dist.locate_file(file)).resolve())
            found.setdefault(where, (dist, file.as_posix()))
    return found


class Collector:
    def __init__(self, root: Path = ROOT, debian: bool | None = None) -> None:
        self.root = root.resolve()
        self.debian = sys.platform == "linux" if debian is None else debian
        self.components: dict[str, Component] = {}
        self.unknown: list[str] = []
        self.missing: list[str] = []
        self.owners = owners()
        self.base = Path(sys.base_prefix).resolve()

    def texts(self, names) -> list[tuple[str, str]]:
        """Licence texts from packaging/licenses/. A missing one is a problem."""
        found = []
        for name in names:
            try:
                found.append(licence_file(name))
            except NoticeError as error:
                self.missing.append(str(error))
        return found

    def component(self, key: str, make) -> Component:
        if key not in self.components:
            self.components[key] = make()
        return self.components[key]

    def known(self, known: Known, version: str = "") -> Component:
        def make() -> Component:
            return Component(
                known.name,
                version,
                known.licence,
                known.url,
                source=known.source,
                texts=self.texts(known.texts),
                note=known.note,
            )

        return self.component("known:" + known.name, make)

    def add(self, dest: str, src: str | None, kind: str = "") -> None:
        """Trace one file of the package. `dest` is its path in the package."""
        if kind in SKIPPED_TYPES or not src or src == "-":
            return
        path = Path(src).resolve()
        name = path.name.lower()
        if self.is_own(path):
            return  # OpenLabel's own file, under LICENSE: the launcher, a file the build made
        try:
            relative = path.relative_to(self.root / "src").as_posix()
        except ValueError:
            relative = None
        if relative is not None:
            for prefix, known, text in APP_PARTS:
                if relative.startswith(prefix):
                    part = self.known(known)
                    if not part.texts:
                        part.texts = [(Path(text).name, (self.root / text).read_text("utf-8"))]
                    part.files.add(dest)
                    return
            return  # OpenLabel's own file, under LICENSE
        if owner := self.owners.get(str(path)):
            dist, file = owner
            embedded = EMBEDDED.get(dist.metadata["Name"].lower())
            if embedded and file.startswith(embedded[0]):
                self.add_embedded(dist, dest)
            else:
                self.add_distribution(dist, dest, name)
            return
        if self.is_python(path):
            self.python().files.add(dest)
            return
        for known in EXTRA:
            if any(fnmatch.fnmatch(name, p) for p in known.patterns):
                self.known(known).files.add(dest)
                return
        if self.debian and (package := self.find_debian(Path(src), path)):
            self.add_debian(*package, dest)
            return
        self.unknown.append(f"{dest} (from {src})")

    @staticmethod
    def find_debian(given: Path, resolved: Path) -> tuple[str, str, str] | None:
        """dpkg knows a file by one path: /lib/... or /usr/lib/... (merged /usr)."""
        paths = [str(given), str(resolved)]
        for path in list(paths):
            if path.startswith("/usr/"):
                paths.append(path.removeprefix("/usr"))
            else:
                paths.append("/usr" + path)
        for path in dict.fromkeys(paths):
            if found := debian_package(path):
                return found
        return None

    def is_own(self, path: Path) -> bool:
        return any(self.root / d in path.parents for d in ("packaging", "build"))

    def is_python(self, path: Path) -> bool:
        name = path.name.lower()
        if re.match(r"(lib)?python3\.?\d+(\.so[.\d]*|\.dll)$", name) or name == "python3.dll":
            return True
        return self.base in path.parents and "site-packages" not in path.parts

    def python(self) -> Component:
        def make() -> Component:
            candidates = [self.base / "LICENSE.txt"]
            candidates.append(
                self.base
                / "lib"
                / f"python{sys.version_info[0]}.{sys.version_info[1]}"
                / "LICENSE.txt"
            )
            texts = [("LICENSE.txt", c.read_text("utf-8")) for c in candidates if c.is_file()][:1]
            return Component(
                "Python",
                platform.python_version(),
                "PSF-2.0",
                "https://www.python.org/",
                texts=texts,
                note="The interpreter and the standard library.",
            )

        return self.component("python", make)

    def add_distribution(self, dist: metadata.Distribution, dest: str, name: str) -> None:
        dist_name = dist.metadata["Name"]
        folder = Path(dest).parts[0] if Path(dest).parts else ""
        if folder.endswith(".libs") or "/.libs/" in dest.replace("\\", "/"):
            for known in VENDORED + EXTRA:
                if HASHED.match(name) and any(fnmatch.fnmatch(name, p) for p in known.patterns):
                    part = self.known(known)
                    part.note = part.note or f"Bundled in the {dist_name} wheel."
                    part.files.add(dest)
                    return
            if not self.listed_by(dist, dest):
                self.unknown.append(f"{dest} (a library bundled by {dist_name})")
                return

        def make() -> Component:
            licence = distribution_licence(dist)
            texts = distribution_texts(dist)
            texts += self.texts(DIST_TEXTS.get(dist_name, ()))
            component = Component(
                dist_name,
                dist.version,
                licence,
                distribution_url(dist),
                texts=texts,
            )
            if WEAK_COPYLEFT.search(licence):
                component.source = f"https://pypi.org/project/{dist_name}/{dist.version}/#files"
            if dist_name in QT_DISTS:
                qt = ".".join(dist.version.split(".")[:3])
                minor = ".".join(qt.split(".")[:2])
                component.source = (
                    f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{qt}-src/"
                    f" (PySide6 and Shiboken) and https://download.qt.io/official_releases/qt/"
                    f"{minor}/{qt}/ (Qt)"
                )
                component.note = QT_NOTE
            return component

        self.component("dist:" + dist_name, make).files.add(dest)
        extra = DIST_EXTRA.get(dist_name)
        webview2 = name.startswith(("microsoft.web.webview2", "webview2"))
        if extra and (dist_name != "pywebview" or webview2):
            self.known(extra).files.add(dest)

    @staticmethod
    def listed_by(dist: metadata.Distribution, dest: str) -> bool:
        """True when the distribution's licence texts name the file ("Files: <pattern>")."""
        where = dest.replace("\\", "/")
        for _, text in distribution_texts(dist):
            for line in text.splitlines():
                patterns = line[6:].split() if line.startswith("Files:") else []
                if any(fnmatch.fnmatch(where, p) for p in patterns):
                    return True
        return False

    def add_debian(self, package: str, source: str, version: str, dest: str) -> None:
        """A library of a Debian package. One component for each source package."""

        def make() -> Component:
            return Component(
                f"{source} (Debian)",
                version,
                "",
                f"https://packages.debian.org/source/{source}",
                source=f"https://snapshot.debian.org/package/{source}/{quote(version)}/",
                check_gpl=False,
            )

        component = self.component("deb:" + source, make)
        component.files.add(dest)
        title = f"copyright of the Debian package {package}"
        if any(t == title for t, _ in component.texts):
            return
        copyright = Path("/usr/share/doc") / package / "copyright"
        if copyright.is_file():
            text = copyright.read_text("utf-8", errors="replace")
            if all(text != known for _, known in component.texts):
                component.texts.append((title, text))
        licences = {name for _, text in component.texts for name in debian_licences(text)}
        listed = f": {', '.join(sorted(licences))}" if licences else ""
        component.licence = f"see the copyright file, which covers the whole source{listed}"
        if package in DEBIAN_DENIED:
            component.licence = "GPL"
            component.check_gpl = True

    def add_embedded(self, dist: metadata.Distribution, dest: str) -> None:
        """A file of a build tool that its licence allows in a program (EMBEDDED)."""
        key = dist.metadata["Name"].lower()
        _, name, licence, note = EMBEDDED[key]

        def make() -> Component:
            return Component(
                name,
                dist.version,
                licence,
                distribution_url(dist),
                texts=distribution_texts(dist),
                note=note,
                gpl_exception=True,
            )

        self.component("embedded:" + key, make).files.add(dest)

    def add_bootloader(self, dest: str) -> None:
        """PyInstaller's bootloader: the program file of the package."""
        self.add_embedded(metadata.distribution("pyinstaller"), dest)

    def check(self) -> list[str]:
        problems = [f"no component for {u}" for u in self.unknown] + self.missing
        for c in self.components.values():
            if not c.texts:
                problems.append(f"{c.name}: no licence text")
            if c.check_gpl and gpl_only(c.licence) and not c.gpl_exception:
                problems.append(f"{c.name}: GPL ({c.licence}) is not allowed in the package")
        return problems


def render(components: list[Component], version: str, windows: bool = False) -> str:
    rule = "=" * 78
    lines = [
        f"OpenLabel {version}: third-party notices",
        "",
        "OpenLabel is licensed under the Apache License 2.0 (LICENSE.txt). This package also",
        "contains the components below. Each component keeps its own licence.",
        "",
        "LGPL components are separate files in the package. You can replace them with",
        "a modified version of the same component: put your files in their place in the",
        "program folder. In the AppImage, extract it first with --appimage-extract.",
        "The 'Source' line of a component tells where its source code is.",
        "",
        *(WINDOWS_NOTE if windows else ()),
        rule,
        "Components",
        rule,
    ]
    for c in components:
        lines.append(f"- {c.name} {c.version}".rstrip() + f": {c.licence}")
    for c in components:
        lines += ["", rule, f"{c.name} {c.version}".rstrip(), rule]
        lines.append(f"Licence: {c.licence}")
        if c.url:
            lines.append(f"Home page: {c.url}")
        if c.source:
            lines.append(f"Source: {c.source}")
        if c.note:
            lines.append(c.note)
        sample = sorted(c.files)[:3]
        more = f" and {len(c.files) - len(sample)} more" if len(c.files) > len(sample) else ""
        lines.append(f"Files: {', '.join(sample)}{more}")
        for title, text in c.texts:
            lines += ["", f"--- {title} ---", "", text.rstrip()]
    return "\n".join(lines) + "\n"


def write(entries, output: Path, version: str, bootloader: str | None = None) -> Path:
    """Trace `entries` ((dest, src, type) tuples) and write the notices to `output`."""
    collector = Collector()
    for entry in entries:
        collector.add(*entry[:3])
    if bootloader:
        collector.add_bootloader(bootloader)
    if problems := collector.check():
        raise NoticeError("Third-party notices are incomplete:\n  " + "\n  ".join(problems))
    components = sorted(collector.components.values(), key=lambda c: c.name.lower())
    output.parent.mkdir(parents=True, exist_ok=True)
    text = render(components, version, windows=sys.platform == "win32")
    output.write_text(text, encoding="utf-8", newline="\n")
    print(f"{output.name}: {len(components)} components")
    return output
