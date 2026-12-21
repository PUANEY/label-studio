"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

from re import escape

from django.conf import settings
from django.conf.urls import include
from django.contrib.auth import views as auth_views
from django.urls import path, re_path, reverse_lazy
from rest_framework import routers
from users import api, views
from users.product_tours import api as product_tours_api

router = routers.DefaultRouter()
router.register(r'users', api.UserAPI, basename='user')

# Keep CSRF enabled for public password forms even with DisableCSRF middleware.
password_reset = views.GuestPasswordResetView.as_view()
password_reset._dont_enforce_csrf_checks = False
password_reset_confirm = auth_views.PasswordResetConfirmView.as_view(
    template_name='users/new-ui/password_reset_confirm.html',
    success_url=reverse_lazy('user-login'),
)
password_reset_confirm._dont_enforce_csrf_checks = False

urlpatterns = [
    re_path(r'^api/', include(router.urls)),
    # Authentication
    path('user/login/', views.user_login, name='user-login'),
    path('user/signup/', views.user_signup, name='user-signup'),
    path('user/account/', views.user_account, name='user-account'),
    path('user/reauthenticate/', views.user_reauthenticate, name='user-reauthenticate'),
    path('password-reset/', password_reset, name='password_reset'),
    path('password-reset', password_reset),
    path(
        'password-reset/done/',
        auth_views.PasswordResetDoneView.as_view(
            template_name='users/new-ui/password_reset.html', extra_context={'done': True}
        ),
        name='password_reset_done',
    ),
    path('user/reset/<uidb64>/<token>/', password_reset_confirm, name='password_reset_confirm'),
    path('user/account/<sub_path>', views.user_account, name='user-account-anything'),
    re_path(r'^logout/?$', views.logout, name='logout'),
    # Token
    path('api/current-user/reset-token/', api.UserResetTokenAPI.as_view(), name='current-user-reset-token'),
    path('api/current-user/token', api.UserGetTokenAPI.as_view(), name='current-user-token'),
    path('api/current-user/step-up', api.UserStepUpAPI.as_view(), name='current-user-step-up'),
    path('api/current-user/whoami', api.UserWhoAmIAPI.as_view(), name='current-user-whoami'),
    # Product tours
    path('api/current-user/product-tour', product_tours_api.ProductTourAPI.as_view(), name='product-tour'),
    path('api/current-user/hotkeys/', api.UserHotkeysAPI.as_view(), name='current-user-hotkeys'),
    re_path(
        rf'^data/{escape(settings.AVATAR_PATH)}/(?P<path>.*)$', api.AvatarFileAPI.as_view(), name='user-avatar-file'
    ),
]
