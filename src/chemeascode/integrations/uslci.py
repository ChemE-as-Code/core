"""The U.S. Life Cycle Inventory Database: the pinned release, and its files on this machine.

USLCI records carry the NREL Data Use Disclaimer. cheme-as-code ships none of them: a user
downloads the two zips (or lets :func:`download` fetch them to the user cache directory), and
they are converted into that user's Brightway project (ADR 0133). Only the addresses, sizes and
hashes of the files, and the UUIDs of two defective records, are here.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from chemeascode.foundation.findings import Finding
from chemeascode.foundation.userdata import user_cache_dir
from chemeascode.integrations.http import fetch_bytes
from chemeascode.integrations.olca import (
    Archive,
    Conversion,
    ImportRefused,
    convert,
    read_library,
    read_package,
)

_CONTENT = "https://raw.githubusercontent.com/FLCAC-admin/uslci-content"


@dataclass(frozen=True)
class RemoteFile:
    url: str
    size: int
    sha256: str

    @property
    def name(self) -> str:
        return self.url.rpartition("/")[2]


@dataclass(frozen=True)
class Release:
    """A release, and the (process, flow) UUIDs of its known defects (see ``olca.convert``)."""

    version: str
    data: RemoteFile
    library: RemoteFile
    library_id: str
    mislinked: frozenset[tuple[str, str]] = frozenset()
    unallocated: frozenset[tuple[str, str]] = frozenset()

    @property
    def database(self) -> str:
        return f"uslci-{self.version}"

    @property
    def biosphere(self) -> str:
        return f"{self.database}-biosphere"

    @property
    def files(self) -> tuple[RemoteFile, RemoteFile]:
        return (self.data, self.library)


RELEASES = {
    "1.2025-06.0": Release(
        version="1.2025-06.0",
        data=RemoteFile(
            f"{_CONTENT}/b6cfae58e65d097367e5dcda0c1701917b1d773d/downloads/"
            "uslci_fy25_q2_01_olca2_4_1_elci_lib_json_ld.zip",
            23_006_824,
            "55437502fc33d193236d50fd87a361880beea82a27139d1803be38ae0f0934b0",
        ),
        library=RemoteFile(
            f"{_CONTENT}/f1069ef6d622d5efbe7458bcc5aec8087ba807c2/downloads/"
            "U.S._electricity_baseline_v1.2025-06.0.zip",
            19_231_416,
            "9fec32a8b5f75560c93d6a34986ee5e1166cd3d1cd257616172a3e041cab2815",
        ),
        library_id="U.S._electricity_baseline_v1.2025-06.0",
        # a coated steel coil takes its steel scrap from a coil coating service
        mislinked=frozenset(
            {("41ecdfe1-8026-3373-96c4-ee1921f2525c", "b9805c17-55a5-3f41-ae31-a866a39232fc")}
        ),
        # an ethanol process gives its wastewater treatment the causal factor 0 for every product
        unallocated=frozenset(
            {("d9cadd89-4203-375a-903a-63197cd29c6a", "08ede23b-a073-4a7a-8552-48eeb63c4291")}
        ),
    )
}


def _refused(file: Path, message: str, hint: str) -> ImportRefused:
    return ImportRefused([Finding(str(file), "error", "cheme.lca-import-file", message, hint=hint)])


def _check(data: bytes, file: RemoteFile, path: Path) -> None:
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != file.size or digest != file.sha256:
        raise _refused(
            path,
            f"not the pinned file: {len(data)} bytes, sha256 {digest}; expected {file.size} "
            f"bytes, sha256 {file.sha256}",
            f"remove it and download {file.url}",
        )


def _load(path: Path, file: RemoteFile) -> bytes:
    """The bytes of *path*, which are those of the pinned *file*."""
    try:
        with path.open("rb") as stream:
            data = stream.read(file.size + 1)  # a larger file fails the check as well
    except OSError as failure:
        raise _refused(path, f"not readable: {failure}", f"download {file.url}") from failure
    _check(data, file, path)
    return data


def download(release: Release, fetch: Callable[..., bytes] = fetch_bytes) -> Path:
    """The directory of the user cache that holds the files of *release*, fetched when they are
    not there yet. A file that is not the pinned one is refused and not kept."""
    folder = user_cache_dir() / "uslci" / release.version
    for file in release.files:
        path = folder / file.name
        if path.exists():
            continue  # checked when it is read
        data = fetch(file.url, max_bytes=file.size)
        _check(data, file, path)
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=folder, delete=False) as temporary:
            temporary.write(data)
        Path(temporary.name).replace(path)
    return folder


def read(release: Release, folder: Path) -> Conversion:
    """The two zips of *release* in *folder* as Brightway databases. Raises
    :class:`~chemeascode.integrations.olca.ImportRefused` with everything that is wrong."""
    with Archive(_load(folder / release.data.name, release.data), release.data.name) as archive:
        package = read_package(archive)
    if package.libraries != [release.library_id]:
        raise _refused(
            folder / release.data.name,
            f"links to the libraries {package.libraries}, not to {release.library_id}",
            "give the files of one release",
        )
    with Archive(
        _load(folder / release.library.name, release.library), release.library.name
    ) as archive:
        library = read_library(archive)
    return convert(
        package,
        library,
        release.database,
        release.biosphere,
        mislinked=release.mislinked,
        unallocated=release.unallocated,
    )


def metadata(release: Release) -> dict[str, str]:
    """What the Brightway databases record about their origin (``brightway.expect``)."""
    return {
        "provider": "USLCI",
        "version": release.version,
        "source": release.data.url,
        "source sha256": release.data.sha256,
        "library": release.library.url,
        "library sha256": release.library.sha256,
        "terms": "NREL Data Use Disclaimer: not for redistribution without its entire notice",
    }
