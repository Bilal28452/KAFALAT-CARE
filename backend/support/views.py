from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, F, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import AccountProfile
from core.pagination import paginate_queryset
from sponsorships.notifications import notify_users
from staff_management.access import (
    get_active_staff_member,
    is_caretaker,
    is_doctor,
    is_teacher,
)
from staff_management.models import StaffMember

from .communication import mark_all_support_read, mark_support_notifications_read
from .constants import ALL_CATEGORY_CHOICES
from .forms import (
    SupportAdminMessageForm,
    SupportAdminTicketForm,
    SupportReplyForm,
    SupportTicketCreateForm,
    SupportTicketFilterForm,
    SupportUrgencyForm,
)
from .models import SupportMessage, SupportTicket
from .permissions import get_admin_users, get_support_role, is_support_admin


TICKET_RATE_LIMIT = 5
TICKET_RATE_WINDOW = timedelta(hours=1)
USER_REPLY_WINDOW = timedelta(days=14)


def _dashboard_context(request, role, page_title):
    if role == AccountProfile.ROLE_DONOR:
        from accounts.views.donor_views import donor_dashboard_context

        context = donor_dashboard_context(request)
    elif role == AccountProfile.ROLE_SPONSOR:
        from accounts.views.sponsor_views import sponsor_dashboard_context

        context = sponsor_dashboard_context(request)
    elif role in {'teacher', 'doctor', 'caretaker'}:
        staff_member = get_active_staff_member(request.user)
        if is_teacher(staff_member):
            from staff_management.views.teacher_views import teacher_shell_context

            context = teacher_shell_context(request, staff_member, 'support')
        elif is_doctor(staff_member):
            from staff_management.views.doctor_views import doctor_shell_context

            context = doctor_shell_context(request, staff_member, 'support')
        elif is_caretaker(staff_member):
            from staff_management.views.caretaker_views import caretaker_shell_context

            context = caretaker_shell_context(request, staff_member, 'support')
        else:
            return None
    elif role == AccountProfile.ROLE_ADMIN:
        from accounts.views.dashboard_views import dashboard_context

        context = dashboard_context(request)
    else:
        return None

    context.update({
        'active_section': 'support',
        'page_title': page_title,
        'communication_role': role,
    })
    return context


def _user_ticket_queryset(user):
    return SupportTicket.objects.filter(requester=user).select_related(
        'requester',
        'assigned_admin',
    ).annotate(
        unread_message_count=Count(
            'messages',
            filter=Q(messages__read_at__isnull=True)
            & ~Q(messages__sender=user)
            & Q(messages__is_internal_note=False),
        ),
    )


def _admin_notification_url(ticket):
    return reverse('support_admin_ticket', kwargs={'pk': ticket.pk})


def _user_notification_url(ticket):
    return reverse('support_ticket_thread', kwargs={'pk': ticket.pk})


def _notify_admins(ticket, title, body):
    notify_users(
        get_admin_users(),
        title,
        body,
        _admin_notification_url(ticket),
        send_email=False,
    )


def _mark_ticket_messages_read(ticket, user, admin_view):
    messages_to_mark = ticket.messages.filter(
        read_at__isnull=True,
        is_internal_note=False,
    )
    if admin_view:
        messages_to_mark = messages_to_mark.filter(sender=ticket.requester)
    else:
        messages_to_mark = messages_to_mark.exclude(sender=user)
    messages_to_mark.update(read_at=timezone.now())


@login_required(login_url='login')
def ticket_list(request):
    role = get_support_role(request.user)
    if role is None:
        return HttpResponseForbidden('Only donors, sponsors, and active teachers, doctors, or caretakers can use support.')

    tickets = _user_ticket_queryset(request.user).order_by('-updated_at', '-pk')
    page_obj, filter_query = paginate_queryset(request, tickets)
    context = _dashboard_context(request, role, 'Contact Admin')
    context.update({
        'tickets': page_obj.object_list,
        'page_obj': page_obj,
        'filter_query': filter_query,
    })
    return render(request, 'support/ticket_list.html', context)


@login_required(login_url='login')
def ticket_create(request):
    role = get_support_role(request.user)
    if role is None:
        return HttpResponseForbidden('Only donors, sponsors, and active teachers, doctors, or caretakers can contact admin.')

    form = SupportTicketCreateForm(
        request.POST if request.method == 'POST' else None,
        requester_role=role,
        requester=request.user,
    )
    if request.method == 'POST' and form.is_valid():
        limit_since = timezone.now() - TICKET_RATE_WINDOW
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            recent_tickets = SupportTicket.objects.filter(
                requester=request.user,
                created_at__gte=limit_since,
            ).count()
            if recent_tickets >= TICKET_RATE_LIMIT:
                form.add_error(None, 'You can create up to five support tickets per hour.')
            else:
                ticket = SupportTicket.objects.create(
                    requester=request.user,
                    requester_role=role,
                    subject=form.cleaned_data['subject'],
                    category=form.cleaned_data['category'],
                    priority=(
                        SupportTicket.PRIORITY_URGENT
                        if form.cleaned_data['urgent_flag']
                        else SupportTicket.PRIORITY_NORMAL
                    ),
                    urgent_flag=form.cleaned_data['urgent_flag'],
                    related_donation=form.cleaned_data.get('related_donation'),
                    related_sponsorship=form.cleaned_data.get('related_sponsorship'),
                )
                SupportMessage.objects.create(
                    ticket=ticket,
                    sender=request.user,
                    body=form.cleaned_data['body'],
                )
                _notify_admins(
                    ticket,
                    f'New support ticket from {ticket.get_requester_role_display()}',
                    f'{ticket.subject} — a new ticket is waiting in the Support Inbox.',
                )
                messages.success(request, 'Your support ticket was sent to the admin team.')
                return redirect('support_ticket_thread', pk=ticket.pk)

    context = _dashboard_context(request, role, 'Contact Admin')
    context.update({
        'form': form,
        'category_labels': dict(ALL_CATEGORY_CHOICES),
    })
    return render(request, 'support/ticket_form.html', context)


@login_required(login_url='login')
def ticket_thread(request, pk):
    role = get_support_role(request.user)
    if role is None:
        return HttpResponseForbidden('Only support users can access this page.')
    ticket = get_object_or_404(
        _user_ticket_queryset(request.user),
        pk=pk,
    )
    reply_form = SupportReplyForm()
    urgency_form = SupportUrgencyForm(initial={'urgent_flag': ticket.urgent_flag})
    reply_error = None

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'urgency':
            urgency_form = SupportUrgencyForm(request.POST)
            if not urgency_form.is_valid():
                reply_error = 'Choose whether this ticket should be flagged urgent.'
            elif ticket.status == SupportTicket.STATUS_CLOSED:
                reply_error = 'Closed tickets cannot be updated.'
            else:
                was_urgent = ticket.urgent_flag
                was_urgent = ticket.urgent_flag
                ticket.urgent_flag = urgency_form.cleaned_data['urgent_flag']
                update_fields = ['urgent_flag', 'updated_at']
                if not ticket.priority_reviewed and ticket.urgent_flag != was_urgent:
                    ticket.priority = (
                        SupportTicket.PRIORITY_URGENT
                        if ticket.urgent_flag
                        else SupportTicket.PRIORITY_NORMAL
                    )
                    update_fields.append('priority')
                ticket.save(update_fields=update_fields)
                if ticket.urgent_flag and not was_urgent:
                    _notify_admins(
                        ticket,
                        'A support ticket was flagged urgent',
                        f'The requester flagged “{ticket.subject}” as urgent.',
                    )
                messages.success(request, 'Urgency flag updated.')
                return redirect('support_ticket_thread', pk=ticket.pk)
        else:
            reply_form = SupportReplyForm(request.POST)
            if reply_form.is_valid():
                now = timezone.now()
                if ticket.status == SupportTicket.STATUS_CLOSED:
                    can_reopen = ticket.closed_at and now <= ticket.closed_at + USER_REPLY_WINDOW
                    if not can_reopen:
                        reply_error = 'This ticket is closed and can no longer receive replies.'
                if reply_error is None:
                    ticket.status = SupportTicket.STATUS_OPEN
                    ticket.closed_at = None
                    SupportMessage.objects.create(
                        ticket=ticket,
                        sender=request.user,
                        body=reply_form.cleaned_data['body'],
                    )
                    ticket.save(update_fields=['status', 'closed_at', 'updated_at'])
                    _notify_admins(
                        ticket,
                        'New reply on a support ticket',
                        f'{ticket.get_requester_role_display()} replied to “{ticket.subject}”.',
                    )
                    messages.success(request, 'Your reply was sent.')
                    return redirect('support_ticket_thread', pk=ticket.pk)

    _mark_ticket_messages_read(ticket, request.user, admin_view=False)
    mark_support_notifications_read(
        request.user,
        _user_notification_url(ticket),
    )
    ticket.refresh_from_db()
    context = _dashboard_context(request, role, ticket.subject)
    context.update({
        'ticket': ticket,
        'conversation_messages': ticket.messages.filter(is_internal_note=False).select_related('sender'),
        'reply_form': reply_form,
        'urgency_form': urgency_form,
        'reply_error': reply_error,
        'reply_window_expired': (
            ticket.status == SupportTicket.STATUS_CLOSED
            and (
                ticket.closed_at is None
                or timezone.now() > ticket.closed_at + USER_REPLY_WINDOW
            )
        ),
    })
    return render(request, 'support/ticket_thread.html', context)


@login_required(login_url='login')
@require_POST
def ticket_close(request, pk):
    role = get_support_role(request.user)
    if role is None:
        return HttpResponseForbidden('Only support users can close a ticket.')
    ticket = get_object_or_404(SupportTicket, pk=pk, requester=request.user)
    if ticket.status != SupportTicket.STATUS_CLOSED:
        ticket.status = SupportTicket.STATUS_CLOSED
        ticket.closed_at = timezone.now()
        ticket.save(update_fields=['status', 'closed_at', 'updated_at'])
        _notify_admins(
            ticket,
            'A support ticket was closed by its requester',
            f'The requester closed “{ticket.subject}”.',
        )
        messages.success(request, 'Your support ticket was closed.')
    return redirect('support_ticket_thread', pk=ticket.pk)


@login_required(login_url='login')
@require_POST
def support_mark_all_read(request):
    mark_all_support_read(request.user)
    messages.success(request, 'All support messages marked as read.')
    if is_support_admin(request.user):
        return redirect('support_admin_inbox')
    return redirect('support_ticket_list')


@login_required(login_url='login')
def admin_inbox(request):
    if not is_support_admin(request.user):
        return HttpResponseForbidden('Only admins can access the Support Inbox.')

    filter_form = SupportTicketFilterForm(request.GET or None)
    tickets = SupportTicket.objects.select_related(
        'requester',
        'assigned_admin',
    ).annotate(
        unread_message_count=Count(
            'messages',
            filter=Q(messages__sender_id=F('requester_id'))
            & Q(messages__read_at__isnull=True)
            & Q(messages__is_internal_note=False),
        ),
    ).order_by('-urgent_flag', '-updated_at', '-pk')
    if filter_form.is_valid():
        filters = filter_form.cleaned_data
        if filters['role']:
            tickets = tickets.filter(requester_role=filters['role'])
        if filters['category']:
            tickets = tickets.filter(category=filters['category'])
        if filters['status']:
            tickets = tickets.filter(status=filters['status'])
        if filters['priority']:
            tickets = tickets.filter(priority=filters['priority'])
        if filters['search']:
            search = filters['search']
            tickets = tickets.filter(
                Q(subject__icontains=search)
                | Q(requester__username__icontains=search)
                | Q(requester__email__icontains=search)
                | Q(requester__first_name__icontains=search)
                | Q(requester__last_name__icontains=search)
                | Q(messages__body__icontains=search)
            ).distinct()
        if filters['unread']:
            tickets = tickets.filter(unread_message_count__gt=0)

    page_obj, filter_query = paginate_queryset(request, tickets)
    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    context.update({
        'page_title': 'Support Inbox',
        'communication_role': AccountProfile.ROLE_ADMIN,
        'filter_form': filter_form,
        'page_obj': page_obj,
        'category_labels': dict(ALL_CATEGORY_CHOICES),
        'filter_query': filter_query,
    })
    return render(request, 'support/admin_inbox.html', context)


@login_required(login_url='login')
def admin_ticket(request, pk):
    if not is_support_admin(request.user):
        return HttpResponseForbidden('Only admins can access support tickets.')
    ticket = get_object_or_404(
        SupportTicket.objects.select_related('requester', 'assigned_admin'),
        pk=pk,
    )
    message_form = SupportAdminMessageForm()
    ticket_form = SupportAdminTicketForm(instance=ticket)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'update':
            previous_assigned_admin_id = ticket.assigned_admin_id
            ticket_form = SupportAdminTicketForm(request.POST, instance=ticket)
            if ticket_form.is_valid():
                updated_ticket = ticket_form.save(commit=False)
                updated_ticket.priority_reviewed = True
                if updated_ticket.status == SupportTicket.STATUS_CLOSED:
                    if ticket.status != SupportTicket.STATUS_CLOSED:
                        updated_ticket.closed_at = timezone.now()
                else:
                    updated_ticket.closed_at = None
                updated_ticket.save()
                if updated_ticket.assigned_admin_id and (
                    updated_ticket.assigned_admin_id != previous_assigned_admin_id
                ):
                    notify_users(
                        [updated_ticket.assigned_admin],
                        'A support ticket was assigned to you',
                        f'“{ticket.subject}” was assigned to you in the Support Inbox.',
                        _admin_notification_url(ticket),
                        send_email=False,
                    )
                messages.success(request, 'Ticket details were updated.')
                return redirect('support_admin_ticket', pk=ticket.pk)
        else:
            message_form = SupportAdminMessageForm(request.POST)
            if message_form.is_valid():
                is_internal_note = message_form.cleaned_data['is_internal_note']
                SupportMessage.objects.create(
                    ticket=ticket,
                    sender=request.user,
                    body=message_form.cleaned_data['body'],
                    is_internal_note=is_internal_note,
                )
                if not is_internal_note:
                    ticket.status = SupportTicket.STATUS_WAITING_USER
                    ticket.closed_at = None
                    ticket.save(update_fields=['status', 'closed_at', 'updated_at'])
                    notify_users(
                        [ticket.requester],
                        'Admin replied to your support ticket',
                        f'The admin team replied to “{ticket.subject}”. Sign in to view the reply.',
                        _user_notification_url(ticket),
                        send_email=False,
                    )
                else:
                    ticket.save(update_fields=['updated_at'])
                messages.success(
                    request,
                    'Internal note added.' if is_internal_note else 'Reply sent to the user.',
                )
                return redirect('support_admin_ticket', pk=ticket.pk)

    _mark_ticket_messages_read(ticket, request.user, admin_view=True)
    mark_support_notifications_read(request.user, _admin_notification_url(ticket))
    from accounts.views.dashboard_views import dashboard_context

    context = dashboard_context(request)
    staff_member = None
    if ticket.requester_role in {'teacher', 'doctor', 'caretaker'}:
        staff_member = StaffMember.objects.filter(user=ticket.requester).first()
    context.update({
        'page_title': f'Support Ticket: {ticket.subject}',
        'communication_role': AccountProfile.ROLE_ADMIN,
        'ticket': ticket,
        'staff_member': staff_member,
        'conversation_messages': ticket.messages.select_related('sender'),
        'message_form': message_form,
        'ticket_form': ticket_form,
    })
    return render(request, 'support/admin_ticket.html', context)
