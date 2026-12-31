from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.utils.cache import patch_vary_headers


class RequestBodyLimit:
    write_methods = {"POST", "PATCH", "PUT", "DELETE"}
    structured_types = {"application/json", "application/x-www-form-urlencoded"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in self.write_methods:
            return self.get_response(request)
        if request.content_type == "multipart/form-data":
            budget = settings.PAPER_MAX_UPLOAD_BYTES + settings.PAPER_MULTIPART_OVERHEAD_BYTES
            message = "Upload exceeds the request limit."
        elif request.content_type in self.structured_types:
            budget = settings.API_MAX_STRUCTURED_BODY_BYTES
            message = "Request body exceeds the size limit."
        else:
            return self.get_response(request)
        declared = request.META.get("CONTENT_LENGTH", "")
        if not declared or not declared.isascii() or not declared.isdecimal() or len(declared) > 12:
            return JsonResponse({"detail": "Supply a valid request length."}, status=411)
        if int(declared) > budget:
            return JsonResponse({"detail": message}, status=413)
        return self.get_response(request)


class LocalDevelopmentCors:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin")
        development_origin = settings.DEMO_MODE and origin in settings.DEVELOPMENT_ORIGINS
        if request.method == "OPTIONS" and development_origin:
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        if development_origin:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = "GET, POST, PATCH, PUT, DELETE, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Content-Type"
            patch_vary_headers(response, ["Origin"])
        return response
