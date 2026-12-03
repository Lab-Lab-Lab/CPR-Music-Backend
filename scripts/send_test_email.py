"""Manual SES smoke test: sends one real email through the configured backend.

Not a pytest test (it used to be named test_send_email.py, so plain `pytest`
collected it and would send the email at import time; see Backend #62).

Run it from a Django shell on a server with SES configured:

    python manage.py shell < scripts/send_test_email.py
"""

from botocore.config import Config
from anymail.backends.amazon_ses import EmailBackend
from django.core.mail import EmailMessage
from django.conf import settings
from django.core.mail import send_mail

settings.ANYMAIL["AMAZON_SES_CLIENT_PARAMS"]["config"] = Config(
    connect_timeout=5,
    read_timeout=5,
)

send_mail("Test", "Test body", None, ["stewarmc@jmu.edu"])
