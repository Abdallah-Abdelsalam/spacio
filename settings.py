
# ------------------------------
# Production settings for spacio.tech
# ------------------------------
CSRF_TRUSTED_ORIGINS = [
    "https://spacio.tech",
    "https://www.spacio.tech",
    "http://spacio.tech",
    "http://www.spacio.tech",
]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True
