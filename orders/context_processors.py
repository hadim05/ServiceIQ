def user_roles(request):

    roles = []

    if request.user.is_authenticated:
        roles = list(
            request.user.groups.values_list("name", flat=True)
        )

    return {
        "user_roles": roles
    }