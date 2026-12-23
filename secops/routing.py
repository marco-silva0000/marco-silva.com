from django.urls import path

from .consumers import SecOpsLiveConsumer

websocket_urlpatterns = [
    path("ws/security/live/", SecOpsLiveConsumer.as_asgi()),
]
