"""Shared helpers for the API tests."""
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.academics.models import Course, Department, Faculty
from apps.accounts import tokens
from apps.accounts.models import User

TEST_SETTINGS = {
    "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend",
    "EMAIL_ASYNC": False,
    "EMAIL_ALLOWED_DOMAIN": "eastdelta.edu.bd",
    # R2 off by default: tests that upload mock the storage module.
    "R2_ENDPOINT": "",
    "R2_ACCESS_KEY": "",
    "R2_SECRET_KEY": "",
    "R2_BUCKET": "",
    "R2_PUBLIC_URL": "",
}


@override_settings(**TEST_SETTINGS)
class ApiTestCase(APITestCase):
    password = "s3cure-Passw0rd"

    def setUp(self):
        super().setUp()
        cache.clear()  # throttle counters live in the cache
        mail.outbox = []
        self.cse = Department.objects.create(code="CSE", name="Computer Science & Engineering")
        self.bba = Department.objects.create(code="BBA", name="Business Administration")

    # ── factories ────────────────────────────────────────────────────────────
    def make_user(self, email="student@eastdelta.edu.bd", verified=True, **extra):
        extra.setdefault("name", "Test Student")
        extra.setdefault("department", self.cse)
        user = User.objects.create_user(email=email, password=self.password, **extra)
        user.email_verified = verified
        user.save(update_fields=["email_verified"])
        return user

    def make_admin(self, email="admin@eastdelta.edu.bd"):
        return User.objects.create_superuser(email=email, password=self.password, name="Admin")

    def make_course(self, code="CSE 111", title="Programming Language I", department=None):
        return Course.objects.create(code=code, title=title, department=department or self.cse)

    def make_faculty(self, short_form="ABC", name="Dr. A. B. C.", department=None):
        return Faculty.objects.create(
            short_form=short_form, name=name, department=department or self.cse
        )

    # ── auth ─────────────────────────────────────────────────────────────────
    def login_as(self, user):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens.create_access_token(user)}")

    def logout(self):
        self.client.credentials()

    def last_code(self):
        """The 6-digit code from the most recent email."""
        import re

        self.assertTrue(mail.outbox, "no email was sent")
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].subject).group(1)
