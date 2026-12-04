"""coopeV3 URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/2.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include
from django.conf.urls.static import static
from django.conf import settings

from . import views

urlpatterns = [
    path('', views.home, name="home"),
    path('home', views.homepage, name="homepage"),
    path('about', views.about, name="about"),
    path('coope-runner', views.coope_runner, name="coope-runner"),
    path('wall-of-fame/<int:pk>', views.wall_of_fame, name="wall-of-fame"),
    path('stats', views.stats, name="stats"),
    path('admin/doc/', include('django.contrib.admindocs.urls')),
    path('admin/', admin.site.urls),
    path('users/', include('users.urls')),
    path('gestion/', include('gestion.urls')),
    path('preferences/', include('preferences.urls')), 
    path('search/', include('search.urls')),
    # Password reset only (login/logout are users.views.loginView/logoutView)
    path('users/password_reset/', auth_views.PasswordResetView.as_view(), name='password_reset'),
    path('users/password_reset/done/', auth_views.PasswordResetDoneView.as_view(), name='password_reset_done'),
    path('users/reset/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(), name='password_reset_confirm'),
    path('users/reset/done/', auth_views.PasswordResetCompleteView.as_view(), name='password_reset_complete'),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)


if settings.USE_DEBUG_TOOLBAR:
    urlpatterns = [
        path('__debug__/', include('debug_toolbar.urls')),
    ] + urlpatterns
