from django.conf import settings


def site_contact(request):
    """Expose deployment-specific contact details to every template."""
    return {"CONTACT_EMAIL": settings.CONTACT_EMAIL}
