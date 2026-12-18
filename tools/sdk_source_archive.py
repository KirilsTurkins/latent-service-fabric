"""Extract a size-bounded, digest-pinned upstream source release into a fresh directory."""
from pathlib import Path, PurePosixPath
import io
import tarfile

from tools.rust_capsule_project import digest, read_file


def extract(archive: Path, output: Path, *, release: str, archive_digest: str,
            archive_bytes: int, source_bytes: int, label: str) -> Path:
    raw = read_file(archive, archive_bytes)
    if digest(raw) != archive_digest:
        raise ValueError(label + '-release-changed')
    output.mkdir(mode=0o700)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:*') as source:
        members = source.getmembers()
        if len(members) > 5000 or sum(member.size for member in members) > source_bytes:
            raise ValueError(label + '-release-extraction-limit')
        seen = set()
        for member in members:
            path = PurePosixPath(member.name)
            if (not path.parts or path.parts[0] != release or '..' in path.parts
                    or path in seen or not (member.isfile() or member.isdir())):
                raise ValueError(label + '-unexpected-release-entry')
            seen.add(path)
        source.extractall(output, members=members, filter='data')
    return output / release
