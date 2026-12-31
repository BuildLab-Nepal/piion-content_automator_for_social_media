from django.contrib.auth.views import LoginView, LogoutView
from django.urls import include, path


urlpatterns = [
    path("api/account/", LoginView.as_view(template_name="pipeline/account.html"), name="studio-account"),
    path("api/account/sign-out/", LogoutView.as_view(), name="studio-sign-out"),
    path("api/", include("pipeline.urls")),
]
