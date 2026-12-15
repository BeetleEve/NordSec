"""Анкеты волонтёров и помощь с конкретным объявлением."""
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Q
from django.db.models.expressions import RawSQL
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.forms import clean_phone
from apps.accounts.models import User
from .models import HelpRequest, Item
from .permissions import moderator_required, visible_items
from .services import audit, notify, notify_moderators


class ApplicationForm(forms.Form):
    skills = forms.ChoiceField(label='Чем вы можете помочь', choices=User.Assistance.choices)
    consent = forms.BooleanField(label='Я ознакомился с условиями обработки персональных данных')


class HelpForm(forms.Form):
    kind = forms.ChoiceField(label='Какая помощь нужна', choices=User.Assistance.choices)
    phone = forms.CharField(label='Телефон для связи', max_length=30,
                            help_text='Номер увидит только волонтёр, который возьмёт запрос.')
    consent = forms.BooleanField(label='Я ознакомился с условиями обработки персональных данных')

    def clean_phone(self):
        return clean_phone(self.cleaned_data['phone'])


def help_url():
    return reverse('dashboard') + '#help'


def can_request(user, item):
    if not user.is_authenticated or item.status != Item.Status.AVAILABLE:
        return False
    if item.expires_at and item.expires_at <= timezone.now():
        return False
    if item.is_reserved:
        return item.reserved_by_id == user.pk
    return item.donor_id == user.pk


def active_requests():
    now = timezone.now()
    return HelpRequest.objects.filter(
        Q(item__expires_at__isnull=True) | Q(item__expires_at__gt=now),
        Q(requester=F('item__donor')) |
        Q(requester=F('item__reserved_by'), item__reserved_until__gt=now),
        item__status=Item.Status.AVAILABLE, status__in=['open', 'taken'],
    )


def dashboard_data(user):
    active = active_requests().select_related('item', 'volunteer')
    data = {'my_requests': active.filter(requester=user)}
    if user.is_volunteer:
        data['taken_requests'] = active.filter(volunteer=user, status='taken')
        data['open_requests'] = HelpRequest.objects.filter(
            pk__in=RawSQL('SELECT id FROM public.open_help_requests', [])
        ).exclude(Q(requester=user) | Q(item__donor=user)).select_related('item').defer('phone').order_by('created_at')
    if user.is_moderator:
        data['applications'] = User.objects.filter(
            role=User.Role.MEMBER, is_active=True, is_superuser=False,
            volunteer_applied_at__isnull=False,
        ).order_by('volunteer_applied_at')
    return data


@login_required
@transaction.atomic
def apply(request):
    user = User.objects.select_for_update().get(pk=request.user.pk)
    if user.is_volunteer or user.is_moderator or user.volunteer_applied_at:
        return redirect(help_url())
    form = ApplicationForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user.volunteer_applied_at = timezone.now()
        user.volunteer_skills = form.cleaned_data['skills']
        user.save(update_fields=['volunteer_applied_at', 'volunteer_skills'])
        notify_moderators('Анкета волонтёра', user.display_name, help_url())
        audit(user, user, 'Подана анкета волонтёра')
        messages.success(request, 'Анкета отправлена модератору.')
        return redirect(help_url())
    return render(request, 'listings/form.html', {
        'form': form, 'page_title': 'Стать волонтёром', 'back_url': 'volunteers',
        'subtitle': 'После одобрения анкеты запросы появятся в личном кабинете.',
        'submit_label': 'Отправить анкету',
    })


@moderator_required
@require_POST
@transaction.atomic
def review_application(request, pk):
    applicant = get_object_or_404(User.objects.select_for_update(), pk=pk, is_active=True,
                                  is_superuser=False, role=User.Role.MEMBER)
    action = request.POST.get('action')
    if (action not in ('approve', 'reject') or not applicant.volunteer_applied_at
            or request.POST.get('revision') != applicant.volunteer_applied_at.isoformat()):
        messages.error(request, 'Анкета изменилась. Обновите страницу.')
        return redirect(help_url())
    applicant.volunteer_applied_at = None
    if action == 'approve':
        applicant.role = User.Role.VOLUNTEER
        result = 'Анкета волонтёра одобрена'
        text = 'Теперь вы можете брать запросы в кабинете.'
    else:
        applicant.volunteer_skills = ''
        result = 'Анкета волонтёра отклонена'
        text = 'Вы можете подать анкету повторно.'
    applicant.save(update_fields=['role', 'volunteer_applied_at', 'volunteer_skills'])
    notify(applicant, result, text, help_url())
    audit(request.user, applicant, result)
    messages.success(request, result + '.')
    return redirect(help_url())


@login_required
@transaction.atomic
def request_help(request, pk):
    user = User.objects.select_for_update().get(pk=request.user.pk)
    item = get_object_or_404(visible_items(user).select_for_update(), pk=pk)
    if not can_request(user, item):
        raise PermissionDenied
    if active_requests().filter(item=item).exists():
        messages.info(request, 'Запрос по этой вещи уже есть в кабинете.')
        return redirect(help_url())
    form = HelpForm(request.POST if request.method == 'POST' else None, initial={'phone': user.phone})
    if request.method == 'POST' and form.is_valid():
        if user.help_requested.filter(created_at__gte=timezone.now()-timedelta(hours=1)).count() >= 3:
            form.add_error(None, 'Можно отправить три запроса в час. Попробуйте позже.')
        else:
            # Бронь могла истечь до очередного запуска фоновой процедуры.
            item.help_requests.filter(status__in=['open', 'taken']).update(
                status='cancelled', updated_at=timezone.now())
            job = HelpRequest.objects.create(item=item, requester=user, kind=form.cleaned_data['kind'],
                                             phone=form.cleaned_data['phone'])
            audit(user, job, 'Запрошена помощь')
            messages.success(request, 'Запрос отправлен волонтёрам.')
            return redirect(help_url())
    limit = ('Запрос действует до конца брони.' if item.is_reserved else
             'Если вещь забронируют, запрос закроется.')
    return render(request, 'listings/form.html', {
        'form': form, 'page_title': 'Попросить помощи', 'back_url': item.get_absolute_url(),
        'subtitle': f'{item.title}. {limit}', 'submit_label': 'Отправить запрос',
    })


@login_required
@require_POST
@transaction.atomic
def change_request(request, pk):
    # Всегда блокируем сначала вещь, затем запрос, как при отмене брони.
    actor = User.objects.select_for_update().get(pk=request.user.pk)
    item_id = get_object_or_404(HelpRequest.objects.only('item_id'), pk=pk).item_id
    item = get_object_or_404(Item.objects.select_for_update(), pk=item_id)
    job = get_object_or_404(HelpRequest.objects.select_for_update(), pk=pk)
    action = request.POST.get('action')
    if job.status not in ('open', 'taken') or not can_request(job.requester, item):
        messages.error(request, 'Запрос уже закрыт.')
        return redirect(help_url())
    if action == 'take':
        if not actor.is_volunteer or actor.pk in (job.requester_id, item.donor_id):
            raise PermissionDenied
        if job.status != 'open':
            messages.info(request, 'Этот запрос уже взял другой волонтёр.')
            return redirect(help_url())
        job.volunteer = actor
        job.status = 'taken'
        title = 'Волонтёр взял запрос'
        notify(job.requester, title, f'{actor.display_name} поможет с вещью «{item.title}».', help_url())
    elif action == 'cancel' and actor.pk == job.requester_id:
        job.status = 'cancelled'
        title = 'Запрос отменён'
    elif actor.is_volunteer and actor.pk == job.volunteer_id and job.status == 'taken':
        if action == 'finish':
            job.status = 'done'
            title = 'Помощь оказана'
        elif action == 'release':
            job.status = 'open'
            job.volunteer = None
            title = 'Запрос снова доступен волонтёрам'
        else:
            raise PermissionDenied
        notify(job.requester, title, item.title, help_url())
    else:
        raise PermissionDenied
    job.save(update_fields=['status', 'volunteer', 'updated_at'])
    audit(actor, job, title)
    messages.success(request, title + '.')
    return redirect(help_url())
