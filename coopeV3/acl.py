from django.contrib.auth.decorators import user_passes_test, permission_required as django_permission_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, get_object_or_404
from django.http import HttpResponseForbidden
from django.urls import reverse
from functools import wraps

from preferences.models import GeneralPreferences

def deny(request):
    """
    Refuse access: anonymous users are sent to the login page, logged-in users get a 403 page
    (redirecting them to the login page looks like they were logged out).
    """
    if not request.user.is_authenticated:
        return redirect(reverse('users:login') + '?next=' + request.path)
    raise PermissionDenied

def permission_required(perm):
    """
    Same as Django's ``permission_required``, but a logged-in user without the permission gets a
    403 page instead of being sent back to the login page.
    """
    return django_permission_required(perm, raise_exception=True)

def _test_required(test):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if test(request.user):
                return view(request, *args, **kwargs)
            return deny(request)
        return wrapper
    return decorator

def admin_required(view):
    """
    Test if the user is staff.
    """
    return _test_required(lambda u: u.is_staff)(view)

def superuser_required(view):
    """
    Test if the user is superuser.
    """
    return _test_required(lambda u: u.is_superuser)(view)

def self_or_has_perm(pkName, perm):
    """
    Test if the user is the request user (pk) or has perm permission.
    """
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = get_object_or_404(User, pk=kwargs[pkName])
            if(user == request.user or request.user.has_perm(perm)):
                return view(request, *args, **kwargs)
            else:
                return deny(request)
        return wrapper
    return decorator

def active_required(view):
    """
    Test if the site is active (:attr:`preferences.models.GeneralPreferences.is_active`).
    Superusers can still use the site when it is inactive (to reactivate it).
    """
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        gp,_ = GeneralPreferences.objects.get_or_create(pk=1)
        if not gp.is_active and not request.user.is_superuser:
            return redirect(reverse('preferences:inactive'))
        return view(request, *args, **kwargs)
    return wrapper
    
def acl_or(*perms):
    """
    Test if a user has one of perms
    """
    def decorator(view):
        @wraps(view)
        def wrapper(request,*args, **kwargs):
            can_pass = request.user.has_perm(perms[0])
            for perm in perms:
                can_pass = can_pass or request.user.has_perm(perm)
            if can_pass:
                return view(request, *args, **kwargs)
            else:
                return deny(request)
        return wrapper
    return decorator

def acl_and(*perms):
    """
    Test if a user has all perms
    """
    def decorator(view):
        @wraps(view)
        def wrapper(request,*args, **kwargs):
            can_pass = request.user.has_perm(perms[0])
            for perm in perms:
                can_pass = can_pass and request.user.has_perm(perm)
            if can_pass:
                return view(request, *args, **kwargs)
            else:
                return deny(request)
        return wrapper
    return decorator

class AutocompleteAccessMixin:
    """
    Restricts an autocomplete view: the user must be logged in and, if :attr:`permissions` is not empty,
    have at least one of them. :attr:`staff_required` and :attr:`superuser_required` add the corresponding checks.
    """
    permissions = ()
    staff_required = False
    superuser_required = False

    def has_access(self, user):
        if not user.is_authenticated:
            return False
        if self.superuser_required and not user.is_superuser:
            return False
        if self.staff_required and not user.is_staff:
            return False
        return not self.permissions or any(user.has_perm(perm) for perm in self.permissions)

    def dispatch(self, request, *args, **kwargs):
        if not self.has_access(request.user):
            return HttpResponseForbidden()
        return super().dispatch(request, *args, **kwargs)
