from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from .requests_models import RoomRequest


def _is_staffish(user):
    """Staff or superuser can review room requests."""
    return user.is_authenticated and (user.is_staff or user.is_superuser)


@login_required
@user_passes_test(_is_staffish)
def request_list(request):
    pending = (
        RoomRequest.objects
        .filter(status=RoomRequest.Status.PENDING)
        .select_related("customer", "room")
        .order_by("-created_at")
    )
    recent = (
        RoomRequest.objects
        .exclude(status=RoomRequest.Status.PENDING)
        .select_related("customer", "room")
        .order_by("-resolved_at")[:20]
    )
    from .requests_models import RecurringBooking
    from django.db.models import Count, Q

    recurring_groups = (
        RecurringBooking.objects
        .filter(status=RecurringBooking.Status.ACTIVE)
        .select_related("customer", "room")
        .annotate(
            pending_count=Count(
                "occurrences",
                filter=Q(occurrences__status=RoomRequest.Status.PENDING),
            ),
        )
        .filter(pending_count__gt=0)
        .order_by("-created_at")
    )

    return render(request, "customers/requests.html", {
        "pending": pending,
        "recent": recent,
        "recurring_groups": recurring_groups,
    })


@login_required
@user_passes_test(_is_staffish)
@require_POST
def request_approve(request, pk):
    rr = get_object_or_404(
        RoomRequest, pk=pk, status=RoomRequest.Status.PENDING
    )
    try:
        session = rr.approve(actor=request.user)
    except Exception as e:
        messages.error(request, _("Could not approve: %(err)s") % {"err": e})
    else:
        messages.success(
            request,
            _("Approved. Session %(ref)s started for %(name)s.") % {
                "ref": session.reference,
                "name": rr.customer.full_name,
            },
        )
    return redirect("customers:requests")


@login_required
@user_passes_test(_is_staffish)
@require_POST
def request_reject(request, pk):
    rr = get_object_or_404(
        RoomRequest, pk=pk, status=RoomRequest.Status.PENDING
    )
    try:
        rr.reject(reason=request.POST.get("reason", "")[:200])
    except Exception as e:
        messages.error(request, _("Could not reject: %(err)s") % {"err": e})
    else:
        messages.success(request, _("Request rejected."))
    return redirect("customers:requests")


# ============================================================
# Recurring group actions
# ============================================================

@login_required
@user_passes_test(_is_staffish)
@require_POST
def recurring_approve_all(request, pk):
    from django.db import transaction
    from .requests_models import RecurringBooking, RoomRequest
    from apps.attendance.services import check_in_customer, CheckInError

    rec = get_object_or_404(RecurringBooking, pk=pk)
    pending = rec.occurrences.filter(status=RoomRequest.Status.PENDING).order_by("requested_start")

    approved = 0
    errors = []
    for r in pending:
        try:
            with transaction.atomic():
                r.approve(actor=request.user)
                approved += 1
        except Exception as e:
            errors.append(f"{r.requested_start:%Y-%m-%d %H:%M}: {e}")

    if approved:
        messages.success(request, _("%(n)s occurrence(s) approved.") % {"n": approved})
    for e in errors[:5]:
        messages.warning(request, e)
    if len(errors) > 5:
        messages.warning(request, _("…and %(n)s more errors.") % {"n": len(errors) - 5})
    return redirect("customers:requests")


@login_required
@user_passes_test(_is_staffish)
@require_POST
def recurring_reject_all(request, pk):
    from django.utils import timezone as tz
    from .requests_models import RecurringBooking, RoomRequest

    rec = get_object_or_404(RecurringBooking, pk=pk)
    reason = request.POST.get("reason", "")[:200]
    rec.occurrences.filter(status=RoomRequest.Status.PENDING).update(
        status=RoomRequest.Status.REJECTED,
        admin_note=reason,
        resolved_at=tz.now(),
    )
    rec.status = RecurringBooking.Status.CANCELLED
    rec.save(update_fields=["status"])
    messages.success(request, _("Recurring booking rejected."))
    return redirect("customers:requests")
