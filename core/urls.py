from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("users", views.UserViewSet, basename="user")

urlpatterns = [
    path("auth/login/", views.LoginView.as_view()),
    path("auth/logout/", views.LogoutView.as_view()),
    path("auth/me/", views.MeView.as_view()),
    path("locations/", views.LocationListView.as_view()),
    path("locations/<str:code>/", views.LocationDetailView.as_view()),
    path("locations/<str:code>/unload/", views.UnloadView.as_view()),
    path("pallets/", views.PalletListView.as_view()),
    path("pallets/load/", views.LoadPalletView.as_view()),
    path("shuttle/", views.ShuttleView.as_view()),
    path("dashboard/stats/", views.DashboardStatsView.as_view()),
    path("dashboard/history/", views.DashboardHistoryView.as_view()),
    path("", include(router.urls)),
]