"""Auth + user endpoints. Paths and JSON shapes mirror the old Spring API."""
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.academics.models import Department
from apps.common.exceptions import Conflict
from apps.materials import storage

from . import emails, tokens
from .models import OtpToken, RefreshToken, User
from .serializers import (
    ChangePasswordSerializer,
    RegisterSerializer,
    ResetPasswordSerializer,
    UserSummarySerializer,
)

Purpose = OtpToken.Purpose

ALLOWED_PROFILE_PIC_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
MAX_PROFILE_PIC_SIZE = 5 * 1024 * 1024


def _issue_otp(email, purpose=OtpToken.Purpose.VERIFY_EMAIL):
    """Create a fresh 6-digit OTP for this email + purpose and send it."""
    # Opportunistic cleanup — replaces the old backend's scheduled purge job.
    OtpToken.objects.filter(expires_at__lt=timezone.now() - timedelta(hours=1)).delete()
    # Only the newest code per purpose is valid; drop the older ones.
    OtpToken.objects.filter(email=email, purpose=purpose).delete()

    otp = f"{secrets.randbelow(1_000_000):06d}"
    OtpToken.objects.create(
        email=email,
        otp_code=otp,
        purpose=purpose,
        expires_at=timezone.now() + timedelta(minutes=settings.OTP_TTL_MINUTES),
    )
    emails.send_otp_email(email, otp, purpose)


def _check_otp(email, otp, purpose):
    """Raise unless `otp` is the live code for this email + purpose.

    A wrong guess counts against the code; after OTP_MAX_ATTEMPTS it is burned
    and the user has to request a new one.
    """
    token = (
        OtpToken.objects.filter(email=email, purpose=purpose, used=False)
        .order_by("-created_at")
        .first()
    )
    if token is None or token.is_expired() or token.attempts >= settings.OTP_MAX_ATTEMPTS:
        raise ValidationError("Invalid or expired code. Request a new one.")
    if not secrets.compare_digest(token.otp_code, str(otp)):
        OtpToken.objects.filter(pk=token.pk).update(attempts=F("attempts") + 1)
        raise ValidationError("Invalid or expired code")
    return token


def _validate_new_password(password, user):
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise ValidationError(" ".join(exc.messages))


def _otp_sent_response(email, http_status=status.HTTP_200_OK):
    return Response(
        {"email": email, "message": "A verification code has been sent to your email."},
        status=http_status,
    )


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    def post(self, request):
        data = RegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        fields = data.validated_data

        email = fields["email"].strip().lower()
        domain = settings.EMAIL_ALLOWED_DOMAIN
        if not email.endswith("@" + domain):
            raise ValidationError(f"Only @{domain} emails are allowed")

        dept_code = (fields.get("department_code") or "").strip().upper()
        if dept_code:
            department = Department.objects.filter(code=dept_code).first()
            if department is None:
                raise ValidationError(f"Unknown department: {dept_code}")
        else:
            department = Department.objects.filter(code="CSE").first()

        _validate_new_password(fields["password"], User(email=email, name=fields["name"]))

        profile = {
            "name": fields["name"],
            "student_id": fields.get("student_id") or None,
            "gender": fields.get("gender") or None,
            "semester_number": fields.get("semester_number"),
            "department": department,
        }

        existing = User.objects.filter(email=email).first()
        if existing is not None:
            if existing.email_verified:
                raise Conflict("An account with this email already exists")
            # Unverified account registering again (typo, lost code): take the
            # new details and password, and send a fresh code.
            for field, value in profile.items():
                setattr(existing, field, value)
            existing.set_password(fields["password"])
            existing.save()
            _issue_otp(email)
            return _otp_sent_response(email)

        User.objects.create_user(email=email, password=fields["password"], **profile)
        _issue_otp(email)
        return _otp_sent_response(email, status.HTTP_201_CREATED)


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        otp = request.data.get("otp") or ""

        _check_otp(email, otp, Purpose.VERIFY_EMAIL)

        user = User.objects.select_related("department").filter(email=email).first()
        if user is None:
            raise ValidationError("No account found for this email")

        user.email_verified = True
        user.save(update_fields=["email_verified"])
        OtpToken.objects.filter(email=email, purpose=Purpose.VERIFY_EMAIL).delete()
        return Response(tokens.auth_response(user))


class ResendOtpView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        user = User.objects.filter(email=email).first()
        if user is None:
            raise ValidationError("No account found for this email")
        if user.email_verified:
            raise ValidationError("This email is already verified")
        _issue_otp(email)
        return _otp_sent_response(email)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        password = request.data.get("password") or ""

        user = User.objects.select_related("department").filter(email=email).first()
        if user is None or not user.check_password(password):
            raise ValidationError("Invalid email or password")
        if not user.email_verified:
            # The frontend parses this exact format to redirect to the verify page.
            raise ValidationError(f"EMAIL_NOT_VERIFIED:{user.email}")

        return Response(tokens.auth_response(user))


class RefreshView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def post(self, request):
        value = request.data.get("refresh_token") or request.data.get("refreshToken") or ""
        token = RefreshToken.objects.select_related("user__department").filter(token=value).first()
        if token is None:
            raise ValidationError("Invalid refresh token")

        user, expired = token.user, token.is_expired()

        # Single-use gate: the DELETE is the claim, NOT the SELECT above. Postgres
        # serialises concurrent DELETEs on a row, so exactly one caller sees
        # rowcount 1 and every loser sees 0. Treating the SELECT as the gate lets
        # two simultaneous refreshes of the same token both mint a valid pair
        # (reproduced with two threads before this was added).
        # RefreshToken has no reverse FKs and no delete signals, so this takes
        # Django's fast-delete path and the count is the real DB rowcount.
        deleted, _ = RefreshToken.objects.filter(pk=token.pk).delete()
        if not deleted:
            raise ValidationError("Invalid refresh token")

        if expired:
            raise ValidationError("Refresh token expired")
        return Response(tokens.auth_response(user))


class ForgotPasswordView(APIView):
    """Email a reset code. Answers the same whether or not the account exists,
    so the endpoint can't be used to find out who is registered."""

    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        if not email:
            raise ValidationError("email is required")
        if User.objects.filter(email=email, email_verified=True).exists():
            _issue_otp(email, Purpose.RESET_PASSWORD)
        return Response({
            "email": email,
            "message": "If an account exists for this email, a reset code has been sent.",
        })


class ResetPasswordView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp"

    def post(self, request):
        data = ResetPasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        email = data.validated_data["email"].strip().lower()

        _check_otp(email, data.validated_data["otp"], Purpose.RESET_PASSWORD)
        user = User.objects.filter(email=email, email_verified=True).first()
        if user is None:
            raise ValidationError("Invalid or expired code")
        _validate_new_password(data.validated_data["new_password"], user)

        with transaction.atomic():
            user.set_password(data.validated_data["new_password"])
            user.save(update_fields=["password"])
            # Sign out every device that had the old password.
            RefreshToken.objects.filter(user=user).delete()
            OtpToken.objects.filter(email=email, purpose=Purpose.RESET_PASSWORD).delete()
        return Response({"message": "Password updated. You can sign in now."})


class LogoutView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token must not block sign-in

    def post(self, request):
        value = request.data.get("refresh_token") or request.data.get("refreshToken")
        if value:
            RefreshToken.objects.filter(token=value).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSummarySerializer(request.user).data)


class ProfilePicView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        file = request.FILES.get("file")
        if file is None or file.size == 0:
            raise ParseError("No file provided")
        if file.size > MAX_PROFILE_PIC_SIZE:
            raise ParseError("Image is too large (max 5 MB)")
        if file.content_type not in ALLOWED_PROFILE_PIC_TYPES:
            raise ParseError("Profile picture must be an image (JPEG/PNG/GIF/WebP)")

        url = storage.upload_profile_pic(file, request.user.id)
        request.user.profile_pic_url = url
        request.user.save(update_fields=["profile_pic_url"])
        return Response({"profilePicUrl": url})


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        data = ChangePasswordSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        if not user.check_password(data.validated_data["current_password"]):
            raise ValidationError("Current password is incorrect")
        _validate_new_password(data.validated_data["new_password"], user)

        with transaction.atomic():
            user.set_password(data.validated_data["new_password"])
            user.save(update_fields=["password"])
            # Other sessions are signed out; this one gets a fresh token pair.
            RefreshToken.objects.filter(user=user).delete()
            return Response(tokens.auth_response(user))
