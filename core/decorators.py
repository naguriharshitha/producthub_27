from django.shortcuts import redirect

# 🔒 Page access control
def role_required(allowed_roles):
    def decorator(view_func):
        def wrapper(request, *args, **kwargs):
            if request.user.category in allowed_roles or request.user.is_superuser:
                return view_func(request, *args, **kwargs)
            return redirect('login')
        return wrapper
    return decorator


# 🔒 Block POST (editing)
def edit_permission_required(allowed_roles):
    def decorator(view_func):
        def wrapper(request, *args, **kwargs):
            if request.method == "POST":
                if request.user.category not in allowed_roles and not request.user.is_superuser:
                    return redirect('login')
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator