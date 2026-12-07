# Modèle de coopeV3/local_settings.py pour la prod (Django 6.1 derrière Apache + gunicorn).
# Reprendre SECRET_KEY et le mot de passe MariaDB de l'ancien local_settings.py
# (garder la même SECRET_KEY : sinon toutes les sessions sont déconnectées).

SECRET_KEY = '...'

DEBUG = False

ALLOWED_HOSTS = ['coope.rezo-rm.fr']

# Django ≥ 4 vérifie l'en-tête Origin : sans ces deux réglages, tous les POST échouent en 403 derrière le proxy.
CSRF_TRUSTED_ORIGINS = ['https://coope.rezo-rm.fr']
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

ADMINS = [('Respo info', 'adresse@exemple.fr')]

EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = 'mail.rezo-rm.fr'
SERVER_EMAIL = 'no-reply-coope@rezo-rm.fr'
DEFAULT_FROM_EMAIL = 'Coopé Technopôle Metz<no-reply-coope@rezo-rm.fr>'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': 'coopeV3',
        'USER': 'coopeV3',
        'PASSWORD': '...',
        'HOST': 'localhost',
        # Les tables sont en latin1 (héritage) : ne pas les convertir pendant cette mise à jour.
        'OPTIONS': {'charset': 'utf8mb4'},
    }
}
