"""A package file the user opened, as the installer shows it; the backend reads it (read_local_package). Plain data."""
from dataclasses import dataclass, field

from .model import ChangelogEntry


@dataclass(slots=True)
class Signature:
    state: str            # ok | nokey | unsigned | bad (a digest or the signature does not match: damaged) | unknown
    key: str = ""         # fingerprint or key ID, as rpmkeys prints it
    signer: str = ""      # the imported key's name ("Fedora (44) <…>"), for "ok"


@dataclass(slots=True)
class LocalRpm:
    path: str
    sha256: str
    file_size: int
    name: str
    epoch: int | None
    version: str
    release: str
    arch: str
    summary: str
    description: str
    url: str
    license: str
    vendor: str
    packager: str
    build_time: int
    install_size: int
    source: bool          # a .src.rpm: can be built, not installed
    requires: list[str]
    recommends: list[str]
    suggests: list[str]
    supplements: list[str]
    provides: list[str]
    conflicts: list[str]
    obsoletes: list[str]
    files: list[str]
    changelog: list[ChangelogEntry]
    scripts: str | None   # `rpm -qp --scripts --triggers --filetriggers`, "" if none; None when rpm could not say
    signature: Signature = field(default_factory=lambda: Signature("unsigned"))

    @property
    def evr(self) -> str:
        return f"{self.epoch}:{self.version}-{self.release}" if self.epoch else f"{self.version}-{self.release}"

    @property
    def nevra(self) -> str:
        return f"{self.name}-{self.evr}.{self.arch}"

    @property
    def adds_repository(self) -> list[str]:
        """Repository files it installs: it brings its own updates."""
        return [f for f in self.files if f.startswith("/etc/yum.repos.d/") and f.endswith(".repo")]


@dataclass(slots=True)
class VerifyResult:
    """`rpm -V` of an installed package, run as the user."""
    changed: list[tuple[str, str, bool]] = field(default_factory=list)  # (path, rpm's flags, a config file)
    missing: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)                  # could not be checked (permissions)

    @property
    def problems(self) -> int:
        return len(self.changed) + len(self.missing)
