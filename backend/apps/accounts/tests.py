from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.utils import timezone

from apps.common.testing import ApiTestCase

from .models import OtpToken, RefreshToken, User

STUDENT = "2104010202@eastdelta.edu.bd"


class RegisterAndVerifyTests(ApiTestCase):
    def register(self, **overrides):
        body = {
            "name": "Rahim Uddin",
            "studentId": "2104010202",
            "email": STUDENT,
            "password": self.password,
            "departmentCode": "CSE",
            "semesterNumber": 5,
        }
        body.update(overrides)
        return self.client.post("/api/auth/register", body, format="json")

    def test_register_creates_unverified_user_and_emails_a_code(self):
        res = self.register()
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["email"], STUDENT)

        user = User.objects.get(email=STUDENT)
        self.assertFalse(user.email_verified)
        self.assertEqual(user.department, self.cse)
        self.assertEqual(user.semester_number, 5)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [STUDENT])
        self.assertIn("verification code", mail.outbox[0].subject)

    def test_register_uses_the_chosen_department(self):
        self.register(departmentCode="bba")
        self.assertEqual(User.objects.get(email=STUDENT).department, self.bba)

    def test_register_rejects_other_domains(self):
        res = self.register(email="someone@gmail.com")
        self.assertEqual(res.status_code, 400)
        self.assertIn("@eastdelta.edu.bd", res.json()["detail"])
        self.assertFalse(User.objects.exists())

    def test_register_rejects_short_or_common_passwords(self):
        self.assertEqual(self.register(password="short").status_code, 400)
        self.assertEqual(self.register(password="password123").status_code, 400)

    def test_register_rejects_unknown_department(self):
        res = self.register(departmentCode="XYZ")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["detail"], "Unknown department: XYZ")

    def test_register_again_before_verifying_updates_details(self):
        self.register()
        res = self.register(name="Rahim U.", password="another-Passw0rd")
        self.assertEqual(res.status_code, 200)
        user = User.objects.get(email=STUDENT)
        self.assertEqual(user.name, "Rahim U.")
        self.assertTrue(user.check_password("another-Passw0rd"))
        self.assertEqual(OtpToken.objects.filter(email=STUDENT).count(), 1)

    def test_register_existing_verified_account_conflicts(self):
        self.make_user(email=STUDENT)
        res = self.register()
        self.assertEqual(res.status_code, 409)

    def test_verify_with_correct_code_returns_tokens(self):
        self.register()
        res = self.client.post(
            "/api/auth/verify-email", {"email": STUDENT, "otp": self.last_code()}, format="json"
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(set(body), {"accessToken", "refreshToken", "tokenType", "expiresIn", "user"})
        self.assertEqual(body["user"]["email"], STUDENT)
        self.assertEqual(body["user"]["department"], {"code": "CSE", "name": self.cse.name})
        self.assertTrue(User.objects.get(email=STUDENT).email_verified)
        self.assertFalse(OtpToken.objects.filter(email=STUDENT).exists())

    def test_verify_with_wrong_code_fails(self):
        self.register()
        code = self.last_code()
        wrong = "000000" if code != "000000" else "111111"
        res = self.client.post("/api/auth/verify-email", {"email": STUDENT, "otp": wrong}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertFalse(User.objects.get(email=STUDENT).email_verified)

    def test_code_is_burned_after_too_many_wrong_guesses(self):
        self.register()
        code = self.last_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(4):
            self.client.post("/api/auth/verify-email", {"email": STUDENT, "otp": wrong}, format="json")
        self.assertEqual(OtpToken.objects.get(email=STUDENT).attempts, 4)
        cache.clear()  # the guesses above also count against the IP throttle
        self.client.post("/api/auth/verify-email", {"email": STUDENT, "otp": wrong}, format="json")

        res = self.client.post("/api/auth/verify-email", {"email": STUDENT, "otp": code}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("Request a new one", res.json()["detail"])
        self.assertFalse(User.objects.get(email=STUDENT).email_verified)

    def test_expired_code_fails(self):
        self.register()
        code = self.last_code()
        OtpToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        res = self.client.post("/api/auth/verify-email", {"email": STUDENT, "otp": code}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_resend_replaces_the_old_code(self):
        self.register()
        first = self.last_code()
        res = self.client.post("/api/auth/resend-otp", {"email": STUDENT}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(OtpToken.objects.filter(email=STUDENT).count(), 1)
        if first != self.last_code():
            res = self.client.post(
                "/api/auth/verify-email", {"email": STUDENT, "otp": first}, format="json"
            )
            self.assertEqual(res.status_code, 400)

    def test_resend_for_verified_account_fails(self):
        self.make_user(email=STUDENT)
        res = self.client.post("/api/auth/resend-otp", {"email": STUDENT}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_otp_endpoints_are_throttled(self):
        statuses = [
            self.client.post("/api/auth/resend-otp", {"email": "x@eastdelta.edu.bd"}, format="json").status_code
            for _ in range(6)
        ]
        self.assertEqual(statuses[-1], 429)


class LoginAndTokenTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user(email=STUDENT)

    def login(self, email=STUDENT, password=None):
        return self.client.post(
            "/api/auth/login", {"email": email, "password": password or self.password}, format="json"
        )

    def test_login_returns_token_pair(self):
        res = self.login(email=STUDENT.upper())
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["id"], str(self.user.id))
        self.assertEqual(res.json()["tokenType"], "Bearer")

    def test_login_wrong_password(self):
        res = self.login(password="nope-nope-nope")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["detail"], "Invalid email or password")

    def test_login_unverified_tells_frontend_to_verify(self):
        self.user.email_verified = False
        self.user.save()
        res = self.login()
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["detail"], f"EMAIL_NOT_VERIFIED:{STUDENT}")

    def test_me_requires_a_valid_token(self):
        self.assertEqual(self.client.get("/api/users/me").status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-jwt")
        self.assertEqual(self.client.get("/api/users/me").status_code, 401)

        access = self.login().json()["accessToken"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        res = self.client.get("/api/users/me")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["email"], STUDENT)
        self.assertEqual(res.json()["studentId"], None)

    def test_refresh_rotates_and_old_token_stops_working(self):
        refresh = self.login().json()["refreshToken"]
        res = self.client.post("/api/auth/refresh", {"refreshToken": refresh}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertNotEqual(res.json()["refreshToken"], refresh)

        again = self.client.post("/api/auth/refresh", {"refreshToken": refresh}, format="json")
        self.assertEqual(again.status_code, 400)

    def test_expired_refresh_token_is_rejected(self):
        refresh = self.login().json()["refreshToken"]
        RefreshToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        res = self.client.post("/api/auth/refresh", {"refreshToken": refresh}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["detail"], "Refresh token expired")

    def test_logout_revokes_the_refresh_token(self):
        refresh = self.login().json()["refreshToken"]
        res = self.client.post("/api/auth/logout", {"refreshToken": refresh}, format="json")
        self.assertEqual(res.status_code, 204)
        self.assertFalse(RefreshToken.objects.filter(token=refresh).exists())


class PasswordResetTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user(email=STUDENT)

    def test_forgot_password_for_unknown_email_sends_nothing_but_looks_the_same(self):
        res = self.client.post("/api/auth/forgot-password", {"email": "ghost@eastdelta.edu.bd"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(mail.outbox, [])

    def test_full_reset_flow(self):
        old_refresh = RefreshToken.objects.create(
            user=self.user, token="old", expires_at=timezone.now() + timedelta(days=1)
        )
        res = self.client.post("/api/auth/forgot-password", {"email": STUDENT}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertIn("reset code", mail.outbox[-1].subject)

        res = self.client.post(
            "/api/auth/reset-password",
            {"email": STUDENT, "otp": self.last_code(), "newPassword": "brand-new-Passw0rd"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("brand-new-Passw0rd"))
        self.assertFalse(RefreshToken.objects.filter(pk=old_refresh.pk).exists())

        login = self.client.post(
            "/api/auth/login", {"email": STUDENT, "password": "brand-new-Passw0rd"}, format="json"
        )
        self.assertEqual(login.status_code, 200)

    def test_reset_rejects_wrong_code_and_weak_password(self):
        self.client.post("/api/auth/forgot-password", {"email": STUDENT}, format="json")
        code = self.last_code()
        wrong = "000000" if code != "000000" else "111111"
        res = self.client.post(
            "/api/auth/reset-password",
            {"email": STUDENT, "otp": wrong, "newPassword": "brand-new-Passw0rd"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        res = self.client.post(
            "/api/auth/reset-password",
            {"email": STUDENT, "otp": code, "newPassword": "12345678"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))

    def test_a_verification_code_cannot_reset_a_password(self):
        OtpToken.objects.create(
            email=STUDENT, otp_code="123456", purpose=OtpToken.Purpose.VERIFY_EMAIL,
            expires_at=timezone.now() + timedelta(minutes=5),
        )
        res = self.client.post(
            "/api/auth/reset-password",
            {"email": STUDENT, "otp": "123456", "newPassword": "brand-new-Passw0rd"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)

    def test_change_password_when_signed_in(self):
        self.login_as(self.user)
        res = self.client.post(
            "/api/users/me/password",
            {"currentPassword": "wrong-one-here", "newPassword": "brand-new-Passw0rd"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)

        res = self.client.post(
            "/api/users/me/password",
            {"currentPassword": self.password, "newPassword": "brand-new-Passw0rd"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("accessToken", res.json())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("brand-new-Passw0rd"))


class ProfilePictureTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user()
        self.login_as(self.user)

    def test_upload_profile_picture(self):
        url = "https://pub-test.r2.dev/profiles/x.png?v=1"
        with mock.patch("apps.materials.storage.upload_profile_pic", return_value=url) as upload:
            res = self.client.post(
                "/api/users/me/profile-pic",
                {"file": SimpleUploadedFile("me.png", b"\x89PNG...", content_type="image/png")},
                format="multipart",
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["profilePicUrl"], url)
        upload.assert_called_once()
        self.user.refresh_from_db()
        self.assertEqual(self.user.profile_pic_url, url)

    def test_profile_picture_must_be_an_image(self):
        res = self.client.post(
            "/api/users/me/profile-pic",
            {"file": SimpleUploadedFile("cv.pdf", b"%PDF", content_type="application/pdf")},
            format="multipart",
        )
        self.assertEqual(res.status_code, 400)

    def test_profile_picture_without_storage_configured_is_a_clear_503(self):
        res = self.client.post(
            "/api/users/me/profile-pic",
            {"file": SimpleUploadedFile("me.png", b"\x89PNG...", content_type="image/png")},
            format="multipart",
        )
        self.assertEqual(res.status_code, 503)
        self.assertIn("storage", res.json()["detail"])


class SeedDataTests(ApiTestCase):
    ADMIN = {"slot": 1, "email": "boss@eastdelta.edu.bd", "password": "admin-Passw0rd",
             "name": "Boss", "student_id": "ADM-001"}

    def test_creates_admin_once_and_leaves_it_alone(self):
        with override_settings(ADMIN_ACCOUNTS=[self.ADMIN]):
            call_command("seed_data", stdout=StringIO(), stderr=StringIO())
            admin = User.objects.get(email="boss@eastdelta.edu.bd")
            self.assertTrue(admin.is_superuser and admin.is_staff and admin.email_verified)
            self.assertEqual(admin.role, User.Role.ADMIN)
            self.assertTrue(admin.check_password("admin-Passw0rd"))

            admin.set_password("rotated-Passw0rd")
            admin.save()
            call_command("seed_data", stdout=StringIO(), stderr=StringIO())
            admin.refresh_from_db()
            self.assertTrue(admin.check_password("rotated-Passw0rd"))

    def test_refuses_to_start_without_an_admin(self):
        with override_settings(ADMIN_ACCOUNTS=[]):
            with self.assertRaises(CommandError):
                call_command("seed_data", stdout=StringIO(), stderr=StringIO())

    def test_render_blueprint_sets_every_admin_variable_the_code_reads(self):
        """The deploy once failed because render.yaml set ADMIN_DEFAULT_PASSWORD
        while settings.py reads ADMIN_PASSWORD_1. Keep the two in step."""
        import re
        from pathlib import Path

        blueprint = (Path(__file__).resolve().parents[2] / "render.yaml").read_text()
        keys = set(re.findall(r"^\s*- key: (\w+)", blueprint, re.M))
        for required in ("ADMIN_EMAIL_1", "ADMIN_PASSWORD_1", "DATABASE_URL", "SECRET_KEY",
                         "BREVO_API_KEY", "MAIL_FROM", "CORS_ALLOWED_ORIGINS"):
            self.assertIn(required, keys)
        self.assertNotIn("ADMIN_DEFAULT_PASSWORD", keys)

    def test_settings_read_the_variables_render_sets(self):
        from config import settings as config_settings

        env = {"ADMIN_EMAIL_1": "a@eastdelta.edu.bd", "ADMIN_PASSWORD_1": "pw-pw-pw-pw"}
        with mock.patch.dict("os.environ", env, clear=False):
            account = config_settings._admin_account(1)
        self.assertEqual(account["email"], "a@eastdelta.edu.bd")
        self.assertEqual(account["password"], "pw-pw-pw-pw")
