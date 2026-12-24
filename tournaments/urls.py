from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("t/new/", views.tournament_new, name="tournament_new"),
    path("t/<int:pk>/", views.tournament, name="tournament"),
    path("t/<int:pk>/edit/", views.tournament_edit, name="tournament_edit"),
    path("t/<int:pk>/leave/", views.leave, name="leave"),
    path("t/<int:pk>/<slug:action>/", views.tournament_action, name="tournament_action"),
    path("match/<int:pk>/<slug:action>/", views.match_action, name="match_action"),
    path("join/", views.join_lookup, name="join_lookup"),
    path("join/<str:code>/", views.join, name="join"),
    path("players/", views.players, name="players"),
    path("players/<int:pk>/", views.player, name="player"),
    path("players/<int:pk>/picture-<int:version>.webp", views.avatar, name="avatar"),
    path("friends/", views.friends, name="friends"),
    path("friends/<int:pk>/<slug:action>/", views.friend_action, name="friend_action"),
    path("account/", views.account, name="account"),
    path("account/password/", auth.PasswordChangeView.as_view(
        template_name="form.html",
        extra_context={"title": "Change password", "button": "Change password"},
        success_url=reverse_lazy("account"),
    ), name="password_change"),
    path("signup/", views.signup, name="signup"),
    path("login/", auth.LoginView.as_view(
        template_name="form.html",
        extra_context={"title": "Log in", "button": "Log in", "offer_signup": True},
    ), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
]
