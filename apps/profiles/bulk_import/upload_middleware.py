"""Apply an HTTP boundary before Django's CSRF parsing consumes uploads."""

from django.core.files.uploadhandler import FileUploadHandler, StopUpload
from django.http import HttpResponse

from apps.profiles.bulk_import.limits import DEFAULT_IMPORT_LIMITS


class ImportUploadLimit(FileUploadHandler):
    def __init__(self, request):
        super().__init__(request)
        self.received = 0

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > DEFAULT_IMPORT_LIMITS.max_file_bytes:
            self.request.roster_too_large = True
            raise StopUpload(connection_reset=True)
        return raw_data

    def file_complete(self, file_size):
        return None


class ImportUploadMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if request.method != "POST" or not getattr(view, "bounded_roster_upload", False):
            return None
        length = request.META.get("CONTENT_LENGTH")
        limit = DEFAULT_IMPORT_LIMITS.max_file_bytes + 64 * 1024
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                return HttpResponse("Invalid request size.", status=400)
            if size > limit:
                return HttpResponse("The roster request exceeds the permitted size.", status=413)
        request.upload_handlers.insert(0, ImportUploadLimit(request))
        return None
