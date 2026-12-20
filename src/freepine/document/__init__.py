"""The label document: model, canonical JSON and the `.fpine` file (ADR-0015)."""

from freepine.document.container import DocumentPackage, load, save
from freepine.document.model import FORMAT_VERSION, LabelDocument, new_id
from freepine.document.serialize import DocumentError, NewerFormatError, from_json, to_json

__all__ = [
    "FORMAT_VERSION",
    "DocumentError",
    "DocumentPackage",
    "LabelDocument",
    "NewerFormatError",
    "from_json",
    "load",
    "new_id",
    "save",
    "to_json",
]
