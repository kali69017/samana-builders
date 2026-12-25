"""Storage for uploads that must not be publicly served.

`MEDIA_ROOT` is handed to Caddy as a `file_server` root (see the Caddyfile's
`handle /media/*`), so every file beneath it is world-readable by URL and no
Django view can intervene — Caddy answers first. Anything sensitive therefore
has to live somewhere Caddy has no route to.

That is all this class does: the same filesystem storage, rooted at
`PROTECTED_MEDIA_ROOT` with no public base URL. `url()` deliberately raises,
so a template that tries `document.file.url` fails loudly during development
rather than rendering a link that 404s in dev and leaks in production.
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.functional import cached_property


class ProtectedFileSystemStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        # `location` is deliberately NOT resolved here. `protected_storage` is
        # instantiated at import time and referenced from a model field, so
        # reading the setting in __init__ freezes whatever MEDIA/PROTECTED root
        # happened to be configured when the module was first imported —
        # `override_settings(PROTECTED_MEDIA_ROOT=...)` then silently has no
        # effect and files land in the real tree. Deferring to `base_location`
        # below matches how FileSystemStorage itself handles MEDIA_ROOT.
        kwargs.setdefault('base_url', None)
        super().__init__(*args, **kwargs)

    @cached_property
    def base_location(self):
        """Resolve the root lazily, defaulting to PROTECTED_MEDIA_ROOT."""
        return self._value_or_setting(self._location, settings.PROTECTED_MEDIA_ROOT)

    def _clear_cached_properties(self, setting, **kwargs):
        """Also invalidate on PROTECTED_MEDIA_ROOT.

        Django's own handler only knows about `MEDIA_ROOT` (see
        `storage/mixins.py`), so without this the lazy `base_location` above
        would still be computed once and then cached forever — correct in
        production, but `override_settings(PROTECTED_MEDIA_ROOT=...)` would go
        on writing into the real tree, which is exactly the trap this class is
        meant to close.
        """
        super()._clear_cached_properties(setting, **kwargs)
        if setting == 'PROTECTED_MEDIA_ROOT':
            self.__dict__.pop('base_location', None)
            self.__dict__.pop('location', None)

    def url(self, name):
        raise ValueError(
            'Protected files have no public URL. Link to the gated download '
            'view instead (e.g. {% url "employee_document_download" doc.pk %}).')


protected_storage = ProtectedFileSystemStorage()
