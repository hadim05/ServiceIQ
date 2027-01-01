from functools import wraps
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.http import JsonResponse



def role_required(*allowed_roles):

    def decorator(view_func):

        @wraps(view_func)
        @login_required
        def wrapper(request, *args, **kwargs):

            if request.user.is_superuser:
                return view_func(request, *args, **kwargs)

            if request.user.groups.filter(
                name__in=allowed_roles
            ).exists():
                return view_func(request, *args, **kwargs)

            return render(
                request,
                "orders/access_denied.html",
                status=403
            )

        return wrapper

    return decorator

def api_role_required(*allowed_roles):

    def decorator(view_func):

        @wraps(view_func)
        def wrapper(request, *args, **kwargs):

            if not request.user.is_authenticated:
                return JsonResponse(
                    {"error": "Authentication required"},
                    status=401
                )

            if request.user.is_superuser:
                return view_func(request, *args, **kwargs)

            if request.user.groups.filter(
                name__in=allowed_roles
            ).exists():
                return view_func(request, *args, **kwargs)

            return JsonResponse(
                {"error": "Access denied"},
                status=403
            )

        return wrapper

    return decorator