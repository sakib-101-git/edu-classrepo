"""Deploy-time warnings, shown by `manage.py check` and on every `migrate`.

They don't stop the server: a site without email or file storage still serves
browsing and login. They make the gap visible in the deploy log instead.
"""
from django.conf import settings
from django.core.checks import Warning, register


@register()
def deploy_config_check(app_configs, **kwargs):
    if settings.DEBUG:
        return []
    warnings = []
    if settings.EMAIL_PROVIDER == "console":
        warnings.append(Warning(
            "No email transport is configured, so verification and password "
            "reset codes are only printed to the log.",
            hint="Set BREVO_API_KEY and MAIL_FROM (Render's free plan blocks SMTP).",
            id="classrepo.W001",
        ))
    r2 = ("R2_ENDPOINT", "R2_ACCESS_KEY", "R2_SECRET_KEY", "R2_BUCKET", "R2_PUBLIC_URL")
    missing = [name for name in r2 if not getattr(settings, name)]
    if missing:
        warnings.append(Warning(
            f"File storage is not configured ({', '.join(missing)} missing), "
            "so uploads will be refused.",
            hint="Set the R2_* variables from your Cloudflare R2 bucket.",
            id="classrepo.W002",
        ))
    return warnings
