from datetime import datetime

from django.template.defaultfilters import date as django_date
from django.utils import timezone
from django_tex.environment import environment
from django_tex.filters import do_latex_escape


def latex_safe(value):
    """
    Filter that replace latex forbidden character by safe character
    """
    return do_latex_escape(value)


def localtime(value):
    """
    Filter that converts an aware datetime to the current time zone (Europe/Paris).
    """
    if isinstance(value, datetime) and timezone.is_aware(value):
        return timezone.localtime(value)
    return value


def date(value, arg=None):
    """
    Same as Django's ``date`` filter but, like in Django templates, aware datetimes are displayed in local time.
    """
    return django_date(localtime(value), arg)


def my_environment(**options):
    env = environment(**options)
    env.filters.update({
        'latex_safe': latex_safe,
        'localtime': localtime,
        'date': date,
    })
    return env
