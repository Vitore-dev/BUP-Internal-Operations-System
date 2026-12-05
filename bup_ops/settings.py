from pathlib import Path
from decouple import config

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost').split(',')

# Applications
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third party
    'azure_auth',

    # Our apps
    'accounts',
    'core',
    'hr',
    'finance',
    #'reception',
    'dashboard',
    'director',
    'employee_services',
    'onboarding',
    'research',
    'global_health',
    'research_support',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'bup_ops.urls'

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
                'core.context_processors.user_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'bup_ops.wsgi.application'

# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME'),
        'USER': config('DB_USER'),
        'PASSWORD': config('DB_PASSWORD'),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5432'),
    }
}

# Custom user model
AUTH_USER_MODEL = 'accounts.CustomUser'

# Azure AD Authentication
AZURE_AUTH = {
    'CLIENT_ID': config('AZURE_AD_CLIENT_ID'),
    'CLIENT_SECRET': config('AZURE_AD_CLIENT_SECRET'),
    'TENANT_ID': config('AZURE_AD_TENANT_ID'),
    'AUTHORITY': f'https://login.microsoftonline.com/{config("AZURE_AD_TENANT_ID")}',
    'REDIRECT_URI': config('AZURE_AD_REDIRECT_URI'),
    'SCOPES': [ 'User.Read'],
    'PUBLIC_URLS': [],
    'USERNAME_ATTRIBUTE': 'preferred_username',
    'PROMPT': 'select_account',
}

AUTHENTICATION_BACKENDS = [
    'azure_auth.backends.AzureBackend',
    'django.contrib.auth.backends.ModelBackend',
]

#LOGIN_URL = '/accounts/login'
LOGIN_REDIRECT_URL = '/'
#LOGOUT_REDIRECT_URL = '/accounts/login'
LOGIN_URL = '/signin/'
LOGOUT_REDIRECT_URL = '/signin/'

# Azure AD Groups
AZURE_GROUPS = {
    'ADMIN':       config('GROUP_ADMIN'),
    'HR':          config('GROUP_HR'),
    'FINANCE':     config('GROUP_FINANCE'),
    #'RECEPTION':   config('GROUP_RECEPTION'),
    'DIRECTOR':    config('GROUP_DIRECTOR'),
    #'OPS_MANAGER': config('GROUP_OPS_MANAGER'),
    # No 'PI' group — PI/Coordinator is tracked per-study on research.Study,
    # not as an Azure-group-driven system role. Remove the GROUP_PI env var
    # once confirmed unused elsewhere.
}

# Email - Microsoft Graph
GRAPH_SENDER_EMAIL = config('GRAPH_SENDER_EMAIL', default='')

# Email through Microsoft Graph
EMAIL_ENABLED = config('EMAIL_ENABLED', default=False, cast=bool)         # off unless switched on in .env
EMAIL_REDIRECT_TO = config('EMAIL_REDIRECT_TO', default='')               # test mode: send EVERYTHING here instead
SITE_BASE_URL = config('SITE_BASE_URL', default='http://localhost:8000')   # used to build links inside emails
APPROVAL_LINK_DAYS = config('APPROVAL_LINK_DAYS', default=7, cast=int)     # how long a PI's approval link works


# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalisation
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Gaborone'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
# Django 5.1+ ignores STATICFILES_STORAGE; this is the current way to say it.
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = Path(config('MEDIA_ROOT', default=str(BASE_DIR / 'media')))

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

SAGE_URL = config('SAGE_URL', default='#')

ONBOARDING_LINK_DAYS = 30                       # how long a new employee's link works
PRIVATE_MEDIA_ROOT = Path(config('PRIVATE_MEDIA_ROOT', default=str(BASE_DIR / 'private_media')))   # attached documents: outside the public /media/ folder


# ---- Live-server settings ----
CSRF_TRUSTED_ORIGINS = [SITE_BASE_URL] if SITE_BASE_URL.startswith('https://') else []
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600

# Without this, an error on the live server leaves no message anywhere.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'WARNING'},
}
