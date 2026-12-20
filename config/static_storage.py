from pathlib import PurePath

from django.contrib.staticfiles.storage import ManifestStaticFilesStorage, StaticFilesStorage


class ReleaseStaticStorage(ManifestStaticFilesStorage):
    """Hash application assets and preserve versioned vendor bytes for SRI."""

    def post_process(self, paths, **options):
        application_assets = {
            name: source for name, source in paths.items() if PurePath(name).parts[0] != "vendor"
        }
        yield from super().post_process(application_assets, **options)

    def url(self, name, force=False):
        if name.startswith("vendor/"):
            return StaticFilesStorage.url(self, name)
        return super().url(name, force=force)
