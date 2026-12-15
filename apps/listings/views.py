"""HTTP layer: authorization, forms and rendering. Workflow lives in services.py."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from apps.accounts.models import User
from . import services, volunteers as volunteer_work
from .forms import ItemForm, ItemReviewForm, ReasonForm
from .models import Item, Category, ItemAction, AuditLog
from .permissions import moderator_required, visible_items, public_items, current_items


def paginate(request, queryset, size=12):
    return Paginator(queryset, size).get_page(request.GET.get('page'))


def try_operation(form, operation):
    try:
        return operation()
    except ValidationError as exc:
        form.add_error(None, exc)
    except IntegrityError:
        form.add_error(None, 'Запись уже изменена другим участником. Обновите страницу и проверьте состояние.')
    return None


def workflow_form(request, *, form, title, subtitle='', submit='Сохранить', back_url='dashboard', operation=None):
    if request.method == 'POST' and form.is_valid():
        result = try_operation(form, operation)
        if result is not None:
            messages.success(request, 'Объявление отправлено на проверку.' if isinstance(form, ItemForm) else 'Изменения сохранены.')
            return redirect(result.get_absolute_url() if hasattr(result, 'get_absolute_url') else back_url)
    return render(request, 'listings/form.html', {'form': form, 'page_title': title, 'subtitle': subtitle, 'submit_label': submit, 'back_url': back_url, 'is_item_form': isinstance(form, ItemForm)})


def home(request):
    return render(request, 'listings/home.html', {
        'items': public_items().select_related('category')[:4],
    })


def catalog(request):
    items = public_items().select_related('category')
    q = request.GET.get('q', '').strip()[:150]
    category = request.GET.get('category', '')
    district = request.GET.get('district', '')
    condition = request.GET.get('condition', '')
    placement = request.GET.get('placement', '')
    if placement in Item.Placement.values:
        items = items.filter(placement=placement)
    if q:
        items = items.filter(Q(title__icontains=q) | Q(description__icontains=q) | Q(size__icontains=q))
    if category:
        items = items.filter(category__slug=category)
    if district in User.District.values:
        items = items.filter(district=district)
    if condition in Item.Condition.values:
        items = items.filter(condition=condition)
    sort = request.GET.get('sort', 'new')
    items = items.order_by('created_at' if sort == 'old' else 'title' if sort == 'title' else '-created_at')
    return render(request, 'listings/catalog.html', {
        'page_obj': paginate(request, items), 'categories': Category.objects.all(),
        'districts': User.District.choices, 'conditions': Item.Condition.choices,
        'filters': {'q': q, 'category': category, 'district': district, 'condition': condition, 'sort': sort, 'placement': placement},
    })


def item_detail(request, pk):
    item = get_object_or_404(visible_items(request.user).select_related('category', 'donor'), pk=pk)
    own = request.user.is_authenticated and item.donor_id == request.user.pk
    staff = request.user.is_authenticated and request.user.is_moderator
    point = None
    if item.latitude is not None and item.longitude is not None:
        point = {'latitude': float(item.latitude) if item.placement == 'street' else round(float(item.latitude), 3), 'longitude': float(item.longitude) if item.placement == 'street' else round(float(item.longitude), 3), 'approximate': item.placement != 'street'}
    return render(request, 'listings/item_detail.html', {
        'map_point': point,
        'can_request_help': volunteer_work.can_request(request.user, item),
        'has_help': request.user.is_authenticated and volunteer_work.active_requests().filter(
            item=item, requester=request.user).exists(),
        'item': item, 'own_item': own, 'staff_item': staff, 'my_booking': item.is_reserved and item.reserved_by_id == request.user.pk,
        'revision': item.updated_at.isoformat(),
        'is_favorite': request.user.is_authenticated and ItemAction.objects.filter(kind=ItemAction.Kind.FAVORITE, user=request.user, item=item).exists(),
        'can_edit': (own or staff) and item.status in [Item.Status.REVIEW, Item.Status.REJECTED, Item.Status.AVAILABLE, Item.Status.EXPIRED],
        'can_withdraw': (own or staff) and item.status in [Item.Status.REVIEW, Item.Status.AVAILABLE, Item.Status.REJECTED],
    })


def item_photo(request, pk):
    item = get_object_or_404(visible_items(request.user), pk=pk)
    if not item.photo:
        raise Http404
    response = FileResponse(item.photo.open('rb'), content_type='image/jpeg')
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, max-age=0, no-store'
    return response


@login_required
def item_create(request):
    form = ItemForm(request.POST or None, request.FILES or None, initial={
        'donor_name': request.user.display_name,
        'contact_phone': request.user.phone, 'district': request.user.district,
        'placement': request.GET.get('placement') if request.GET.get('placement') in Item.Placement.values else Item.Placement.HOME,
    })
    return workflow_form(request, form=form, title='Разместить вещь',
                         subtitle='',
                         submit='Отправить на проверку', operation=lambda: services.submit_item(request.user, form))


@login_required
def item_edit(request, pk):
    item = get_object_or_404(visible_items(request.user), pk=pk)
    if item.donor_id != request.user.pk and not request.user.is_moderator:
        raise PermissionDenied
    if item.status not in (Item.Status.REVIEW, Item.Status.REJECTED, Item.Status.AVAILABLE, Item.Status.EXPIRED):
        messages.error(request, 'Редактирование недоступно для текущего состояния вещи.')
        return redirect(item)
    form = ItemForm(request.POST or None, request.FILES or None, instance=item)
    return workflow_form(request, form=form, title='Редактировать объявление', submit='Сохранить изменения',
                         back_url=item.get_absolute_url(), operation=lambda: services.edit_item(request.user, pk, form))


@moderator_required
def item_review(request, pk):
    item = get_object_or_404(Item, pk=pk)
    if request.method == 'GET':
        return redirect(item)
    form = ItemReviewForm(request.POST)
    if form.is_valid():
        result = try_operation(form, lambda: services.review_item(request.user, pk, **form.cleaned_data))
        if result:
            messages.success(request, 'Объявление опубликовано.' if result.status == Item.Status.AVAILABLE else 'Объявление отклонено.')
            return redirect('workspace')
    for errors in form.errors.values():
        for error in errors:
            messages.error(request, error)
    return redirect(item)


@login_required
def item_withdraw(request, pk):
    item = get_object_or_404(visible_items(request.user), pk=pk)
    if item.donor_id != request.user.pk and not request.user.is_moderator:
        raise PermissionDenied
    form = ReasonForm(request.POST or None)
    return workflow_form(request, form=form, title='Закрыть объявление', subtitle=item.title,
                         back_url=item.get_absolute_url(), operation=lambda: services.withdraw_item(request.user, pk, form.cleaned_data['reason']))


@login_required
@require_POST
def favorite_toggle(request, pk):
    item = get_object_or_404(visible_items(request.user), pk=pk)
    favorite, created = ItemAction.objects.get_or_create(kind=ItemAction.Kind.FAVORITE, user=request.user, item=item)
    if not created:
        favorite.delete()
    return redirect(item)


@login_required
def favorites(request):
    items = visible_items(request.user).filter(actions__user=request.user, actions__kind=ItemAction.Kind.FAVORITE).select_related('category')
    return render(request, 'listings/favorites.html', {'page_obj': paginate(request, items)})


@login_required
def dashboard(request):
    context = {
        'own_items': Item.objects.filter(donor=request.user).select_related('category')[:6],
        'booking': current_items().filter(reserved_by=request.user, reserved_until__gt=timezone.now()).first(),
    }
    if request.user.is_moderator:
        queue = current_items().filter(status=Item.Status.REVIEW).order_by('updated_at', 'pk')
        context.update(pending_items=queue.count(), pending_list=queue[:5])
    context.update(volunteer_work.dashboard_data(request.user))
    if context['booking']:
        context['booking_has_help'] = any(job.item_id == context['booking'].pk for job in context['my_requests'])
    response = render(request, 'listings/dashboard.html', context)
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
def my_items(request):
    items = Item.objects.filter(donor=request.user).select_related('category')
    return render(request, 'listings/my_items.html', {'page_obj': paginate(request, items)})


def volunteers(request):
    return render(request, 'listings/volunteers.html')


@moderator_required
def workspace(request):
    status = request.GET.get('status', Item.Status.REVIEW)
    q = request.GET.get('q', '').strip()[:150]
    items = Item.objects.select_related('category', 'donor')
    if status == Item.Status.REVIEW:
        items = current_items().filter(status=status).select_related('category', 'donor').order_by('updated_at', 'pk')
    elif status in Item.Status.values:
        items = items.filter(status=status)
    if q:
        items = items.filter(Q(title__icontains=q) | Q(contact__name__icontains=q) | Q(donor__username__icontains=q))
    return render(request, 'listings/workspace.html', {
        'status': status, 'q': q, 'status_choices': Item.Status.choices, 'page_obj': paginate(request, items, 15),
    })


@login_required
@require_POST
def book_item(request, pk):
    try:
        item = services.book_item(request.user, pk)
    except Item.DoesNotExist:
        raise Http404
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
        return redirect('catalog')
    messages.success(request, 'Вещь забронирована. Бронь доступна в кабинете.')
    return redirect(item)


@login_required
@require_POST
def cancel_booking(request, pk):
    try:
        services.cancel_booking(request.user, pk)
    except Item.DoesNotExist:
        raise Http404
    messages.success(request, 'Бронь отменена.')
    return redirect('dashboard')


@login_required
def notifications(request):
    return render(request, 'listings/notifications.html', {'page_obj': paginate(request, request.user.notifications.all(), 20)})


@login_required
@require_POST
def notifications_read(request):
    request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
    messages.success(request, 'Все уведомления отмечены прочитанными.')
    return redirect('notifications')


@moderator_required
def audit_log(request):
    events = AuditLog.objects.select_related('actor')
    q = request.GET.get('q', '').strip()[:100]
    if q:
        events = events.filter(Q(action__icontains=q) | Q(note__icontains=q))
    return render(request, 'listings/audit.html', {'page_obj': paginate(request, events, 25), 'q': q})


def about(request):
    return render(request, 'listings/about.html')


def privacy(request):
    return render(request, 'listings/privacy.html')


def error403(request, exception=None):
    return render(request, 'errors/error.html', {'code': '403', 'heading': 'Нет доступа', 'description': 'У вас нет доступа к этой странице.'}, status=403)


def error404(request, exception=None):
    return render(request, 'errors/error.html', {'code': '404', 'heading': 'Страница не найдена', 'description': 'Возможно, запись недоступна или ссылка устарела.'}, status=404)


def error500(request):
    return render(request, 'errors/error.html', {'code': '500', 'heading': 'Не удалось открыть страницу', 'description': 'Попробуйте позже. Если вы отправляли форму, проверьте запись в личном кабинете перед повторной отправкой.'}, status=500)


@login_required
def item_contact(request, pk):
    item = get_object_or_404(visible_items(request.user).select_related('contact', 'donor'), pk=pk)
    if item.placement == Item.Placement.STREET:
        return redirect(item)
    if item.status != Item.Status.AVAILABLE:
        messages.info(request, 'Это объявление уже закрыто.')
        return redirect(item)
    response = render(request, 'listings/item_contact.html', {'item': item})
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
@require_POST
def item_signal(request, pk):
    obj = get_object_or_404(visible_items(request.user), pk=pk)
    kind = request.POST.get('kind')
    try:
        services.signal_item(request.user, obj.pk, kind)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
    else:
        messages.success(request, 'Жалоба отправлена модератору.')
    return redirect('catalog')
