from pathlib import Path

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.accounts.forms import ProfileForm, ProfileLinkFormSet
from apps.accounts.models import Profile
from apps.catalog.search import match_text
from config.media import MediaWriteError, delete_media, deliver_media, retire_media, store_upload


class PeopleSearchForm(forms.Form):
    q = forms.CharField(label="Имя или описание", max_length=120, required=False)


def _public_profiles():
    return Profile.objects.filter(user__is_active=True, is_public=True).exclude(display_name="")


@require_safe
def people(request):
    form = PeopleSearchForm(request.GET)
    profiles = _public_profiles()
    if form.is_valid():
        profiles = match_text(profiles, form.cleaned_data["q"], "display_name", "bio")
    else:
        profiles = profiles.none()
    return render(request, "accounts/people.html", {
        "form": form,
        "page_obj": Paginator(profiles, 18).get_page(request.GET.get("page")),
    })


@require_safe
def profile(request, pk):
    member = get_object_or_404(_public_profiles(), pk=pk)
    return render(request, "accounts/profile.html", {"member": member, "links": member.public_links})


@require_safe
def avatar(request, pk):
    member = get_object_or_404(_public_profiles(), pk=pk)
    image = member.avatar
    image_types = {
        ".gif": "image/gif", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
    }
    content_type = image_types.get(Path(image.name).suffix.lower()) if image else None
    if not content_type:
        raise Http404
    return deliver_media(request, image, content_type=content_type)


@login_required
@permission_required("accounts.change_profile", raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def profile_edit(request):
    post = request.method == "POST"
    profiles = Profile.objects.filter(user=request.user)
    if not post:
        try:
            member = profiles.get()
        except Profile.DoesNotExist:
            member = Profile(user=request.user)
        form = ProfileForm(instance=member)
        links = ProfileLinkFormSet(instance=member)
    else:
        stored = []
        try:
            with transaction.atomic():
                member, _ = profiles.select_for_update().get_or_create(user=request.user)
                old_avatar = member.avatar
                form = ProfileForm(request.POST, request.FILES, instance=member)
                links = ProfileLinkFormSet(request.POST, instance=member)
                saved = form.is_valid() and links.is_valid()
                if saved:
                    upload = request.FILES.get("avatar")
                    if upload:
                        store_upload(member.avatar, upload, stored)
                    links.instance = form.save()
                    links.save()
                    if old_avatar.name != member.avatar.name:
                        retire_media(Profile, "avatar", old_avatar, member._state.db)
        except Exception as exc:
            for storage, name in stored:
                delete_media(storage, name)
            if not isinstance(exc, MediaWriteError):
                raise
            form.add_error("avatar", str(exc))
        else:
            if saved:
                messages.success(request, "Профиль сохранён.")
                return redirect("accounts:dashboard")
    return render(request, "accounts/profile_edit.html", {"form": form, "links": links})


@login_required
@require_safe
def dashboard(request):
    return render(request, "accounts/dashboard.html", {
        "member": Profile.objects.filter(user=request.user).first(),
        "unread_count": request.user.notifications.filter(is_read=False).count(),
    })


@login_required
@require_safe
def notifications(request):
    page_obj = Paginator(request.user.notifications.order_by("-created_at", "-pk"), 12).get_page(
        request.GET.get("page")
    )
    for notice in page_obj:
        if notice.link.startswith("/") and url_has_allowed_host_and_scheme(notice.link, allowed_hosts=set()):
            notice.local_link = notice.link
    return render(request, "accounts/notifications.html", {"page_obj": page_obj})


@login_required
@require_POST
@transaction.atomic
def read_notification(request, pk):
    notice = get_object_or_404(request.user.notifications.select_for_update(), pk=pk)
    notice.mark_read()
    return redirect("accounts:notifications")
