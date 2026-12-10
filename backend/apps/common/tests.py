import io
import json
import urllib.error
from unittest import mock

from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase, override_settings

from .email_backends import BrevoEmailBackend, BrevoError, build_payload
from .exceptions import _flatten


class BrevoBackendTests(SimpleTestCase):
    def message(self):
        msg = EmailMultiAlternatives(
            subject="123456 is your code", body="plain", from_email="EDU ClassRepo <no-reply@x.edu>",
            to=["student@eastdelta.edu.bd"],
        )
        msg.attach_alternative("<b>html</b>", "text/html")
        return msg

    def test_payload_matches_brevo_api(self):
        payload = build_payload(self.message())
        self.assertEqual(payload["sender"], {"name": "EDU ClassRepo", "email": "no-reply@x.edu"})
        self.assertEqual(payload["to"], [{"email": "student@eastdelta.edu.bd"}])
        self.assertEqual(payload["subject"], "123456 is your code")
        self.assertEqual(payload["textContent"], "plain")
        self.assertEqual(payload["htmlContent"], "<b>html</b>")

    def test_send_posts_json_with_api_key(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"messageId": "abc"}'
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            sent = BrevoEmailBackend(api_key="xkeysib-test").send_messages([self.message()])
        self.assertEqual(sent, 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(request.get_header("Api-key"), "xkeysib-test")
        self.assertEqual(json.loads(request.data)["to"][0]["email"], "student@eastdelta.edu.bd")

    def test_api_errors_raise_unless_silent(self):
        error = urllib.error.HTTPError(
            "https://api.brevo.com/v3/smtp/email", 401, "Unauthorized", {}, io.BytesIO(b'{"code":"unauthorized"}')
        )
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(BrevoError):
                BrevoEmailBackend(api_key="bad").send_messages([self.message()])
        error.fp = io.BytesIO(b"{}")
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.assertEqual(BrevoEmailBackend(api_key="bad", fail_silently=True).send_messages([self.message()]), 0)


class ErrorShapeTests(SimpleTestCase):
    def test_flatten_turns_any_drf_error_into_one_string(self):
        self.assertEqual(_flatten({"detail": "Nope"}), "Nope")
        self.assertEqual(_flatten({"email": ["Enter a valid email address."]}), "email: Enter a valid email address.")
        self.assertEqual(_flatten({"non_field_errors": ["Bad"]}), "Bad")
        self.assertEqual(_flatten(["first", "second"]), "first")


class DeployCheckTests(SimpleTestCase):
    @override_settings(DEBUG=False, EMAIL_PROVIDER="console", R2_BUCKET="")
    def test_warns_about_missing_email_and_storage(self):
        from .checks import deploy_config_check

        ids = {w.id for w in deploy_config_check(None)}
        self.assertEqual(ids, {"classrepo.W001", "classrepo.W002"})
