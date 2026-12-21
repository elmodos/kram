"""`DnfBackend`: kram.backends.base.Backend over libdnf5 and rpm. Every method imports the module that does the work
when it is called: making the backend, and reading its capabilities or watched files, loads neither library."""
from functools import cached_property

from ..base import Capabilities

SYSTEM_CACHEDIR = "/var/cache/libdnf5"  # libdnf5's system_cachedir; read from its config only when counting


class DnfBackend:
    capabilities = Capabilities(groups=True, environments=True, copr=True, mirrors=True, advisories=True,
                                upgrade_simulation=True)
    watched_files = (
        f"{SYSTEM_CACHEDIR}/*/repodata/repomd.xml",  # a repository refreshed (dnf-makecache.timer, Kram's Reload)
        "/var/lib/rpm/rpmdb.sqlite",                 # a transaction ran
        "/etc/yum.repos.d/*.repo",                   # a repository enabled, disabled, added or removed
        "/etc/dnf/repos.override.d/*.repo",          # Kram's own enable and disable (dnf5 config-manager)
        "/usr/share/dnf5/repos.d/*.repo",            # the distribution's repositories
        "/etc/distro.repos.d/*.repo",                # the distribution's repositories, as some releases ship them
        "/etc/dnf/libdnf5.conf.d/*",                 # drop-in configuration
        "/etc/dnf/dnf.conf",                         # excludes
        "/etc/dnf/versionlock.toml",
    )

    @cached_property
    def compare_versions(self):
        from .evr import evr_cmp
        return evr_cmp

    def new_catalog(self):
        from .catalog import Catalog
        return Catalog()

    def equivalent_command(self, request):
        from .command import dnf5_command
        return dnf5_command(request)

    # ---------------------------------------------------------------- the update checker

    def update_summary(self):
        from .updates import open_system_base, summarize
        return summarize(open_system_base())

    def is_lock_error(self, error):
        from .updates import is_lock_error
        return is_lock_error(error)

    # ---------------------------------------------------------------- the installed system

    def file_owners(self, paths):
        from .rpmdb import file_owners
        return file_owners(paths)

    def current_session(self):
        from .rpmdb import current_session
        return current_session()

    # ---------------------------------------------------------------- a package file

    def read_local_package(self, path):
        from . import local_rpm
        return local_rpm.read(path)

    def verify_command(self, package):
        from . import local_rpm
        return local_rpm.verify_command(package.name, package.version, package.release, package.arch)

    def parse_verify(self, output):
        from . import local_rpm
        return local_rpm.parse_verify(output)

    # ---------------------------------------------------------------- cleanup

    def measure_caches(self):
        from . import cache
        return cache.measure()

    def clean_user_cache(self):
        from . import cache
        cache.clean_user_cache()

    def find_leftovers(self):
        from . import leftovers
        return leftovers.scan()

    def classify_leftovers(self, found, unreadable):
        from . import leftovers
        return leftovers.classify(found, unreadable)

    # ---------------------------------------------------------------- repositories

    def repository_removal(self, path, owner):
        from .repo_files import removal
        return removal(path, owner)

    def mirror_source(self, repo, variables):
        from . import mirrors
        return mirrors.source_of(repo, variables)

    def fetch_mirrors(self, source, *, post, done, failed):
        from . import mirrors
        return mirrors.fetch_mirrors(source, post=post, done=done, failed=failed)

    def speed_test(self, mirrors, post, on_probe, on_done):
        from .mirrors import speed_test
        return speed_test(mirrors, post, on_probe, on_done)

    # ---------------------------------------------------------------- the next release

    def simulate_upgrade(self, target, cancel, report):
        from . import upgrade_audit
        return upgrade_audit.simulate(target, cancel, report)
