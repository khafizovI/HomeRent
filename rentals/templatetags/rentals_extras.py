from __future__ import annotations

from django import template

from rentals.utils import display_initial_for_user, display_name_for_user

register = template.Library()


@register.filter
def display_name(user):
    return display_name_for_user(user)


@register.filter
def display_initial(user):
    return display_initial_for_user(user)
