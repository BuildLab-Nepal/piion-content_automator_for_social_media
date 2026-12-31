from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler, StopUpload


class PaperUploadBudget(FileUploadHandler):
    """Stop the multipart stream before default handlers store excess file bytes."""

    def __init__(self, request=None):
        super().__init__(request)
        self.received = 0

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > settings.PAPER_MAX_UPLOAD_BYTES:
            self.request.paper_upload_limit_exceeded = True
            raise StopUpload(connection_reset=True)
        return raw_data

    def file_complete(self, file_size):
        return None
