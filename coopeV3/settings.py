"""
Django settings for coopeV3 project.

Settings are read, in order of priority, from:
  1. ``coopeV3/local_settings.py`` (gitignored, used in production),
  2. environment variables (``COOPE_*``),
  3. the development defaults below.

See https://docs.djangoproject.com/en/stable/topics/settings/
"""

import os
from pathlib import Path


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes", "on")


# Build paths inside the project like this: BASE_DIR / "subdir".
BASE_DIR = Path(__file__).resolve().parent.parent


# Defaults (overridden by environment variables, then by local_settings.py)

SECRET_KEY = os.environ.get("COOPE_SECRET_KEY", "dev-insecure-secret-key-do-not-use-in-production")

DEBUG = env_bool("COOPE_DEBUG", True)

ALLOWED_HOSTS = [h for h in os.environ.get("COOPE_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",") if h]

ADMINS = []

EMAIL_HOST = ""

SERVER_EMAIL = ""

# In development, emails (welcome email, password reset...) are printed in the console.
EMAIL_BACKEND = os.environ.get("COOPE_EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("COOPE_DB_PATH", BASE_DIR / "db.sqlite3"),
    }
}

try:
    from .local_settings import *  # noqa: F401,F403
except ImportError:
    pass


# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.admindocs',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'gestion',
    'users',
    'preferences',
    'coopeV3',
    'search',
    'dal',
    'dal_select2',
    'simple_history',
    'django_tex',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'simple_history.middleware.HistoryRequestMiddleware',
    'django.contrib.admindocs.middleware.XViewMiddleware',
]

# django-debug-toolbar is a dev-only dependency (requirements-dev.txt)
USE_DEBUG_TOOLBAR = False
if DEBUG and not env_bool("COOPE_DISABLE_DEBUG_TOOLBAR"):
    try:
        import debug_toolbar  # noqa: F401
        USE_DEBUG_TOOLBAR = True
        INSTALLED_APPS.append('debug_toolbar')
        MIDDLEWARE.append('debug_toolbar.middleware.DebugToolbarMiddleware')
    except ImportError:
        pass

ROOT_URLCONF = 'coopeV3.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
    {
        'NAME': 'tex',
        'BACKEND': 'django_tex.engine.TeXEngine',
        'APP_DIRS': True,
        'OPTIONS': {
            'environment': 'gestion.environment.my_environment',
        }
    },
]

WSGI_APPLICATION = 'coopeV3.wsgi.application'

# Keep integer primary keys (existing migrations use AutoField)
DEFAULT_AUTO_FIELD = 'django.db.models.AutoField'

# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]


# Internationalization

LANGUAGE_CODE = 'fr-fr'

TIME_ZONE = 'Europe/Paris'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'staticfiles']
STATIC_ROOT = BASE_DIR / 'static'

LOGIN_URL = '/users/login'

MEDIA_ROOT = BASE_DIR / 'mediafiles'
MEDIA_URL = '/media/'

INTERNAL_IPS = ["127.0.0.1"]

EMAIL_SUBJECT_PREFIX = "[Coopé Technopôle Metz] "

# django-tex: LaTeX compiler used to generate PDFs (invoices, bulletins...)
LATEX_INTERPRETER = os.environ.get("COOPE_LATEX_INTERPRETER", "lualatex")
