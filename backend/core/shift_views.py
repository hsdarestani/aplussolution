from threading import Thread

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import AuditLog, Notification, Shift, User, WorkerProfile
from .permissions import IsAdminOrManager
from .operational_notifications import notify_admins_shift_claimed, notify_claimed_workers_shift_changed, notify_open_shift_available, notify_worker_shift_event
from .premium_approval_models import ShiftPickupRequest
from .premium_services import get_policy
from .services import audit
from .shift_api import ShiftApiSerializer
from .shift_service import (
    claim_shift,
    claimed_slots,
    ensure_shift_publish_allowed,
    ensure_slots,
    ensure_worker_can_claim,
    open_slots,
    refresh_shift_state,
    release_shift,
)
from .shift_slots import ShiftSlot
from .shift_rules import shift_visible_to_worker


SYNTHETIC_MIGRATION_EMAIL_SUFFIX = '@sync.invalid'


def _shift_change_snapshot(shift):
    starts_at = timezone.localtime(shift.starts_at) if shift.starts_at else None
    ends_at = timezone.localtime(shift.ends_at) if shift.ends_at else None
    groups = {
        'service': 'Service',
        'front_office': 'Front Office',
        'housekeeping': 'Housekeeping',
    }
    group_values = getattr(shift, 'schedule_groups', None) or []
    return {
        'Beginn': starts_at.strftime('%d.%m.%Y %H:%M') if starts_at else '',
        'Ende': ends_at.strftime('%d.%m.%Y %H:%M') if ends_at else '',
        'Kunde': getattr(getattr(shift, 'client', None), 'name', '') or '',
        'Einsatzort': getattr(getattr(shift, 'location', None), 'name', '') or '',
        'Position': getattr(getattr(shift, 'position', None), 'name', '') or '',
        'Notiz': str(getattr(shift, 'notes', '') or '').strip(),
        'Mitarbeiterzahl': str(int(getattr(shift, 'required_count', 1) or 1)),
        'Pause': f"{int(getattr(shift, 'break_minutes', 0) or 0)} Min.",
        'Bestätigung': 'Erforderlich' if getattr(shift, 'confirmation_required', False) else 'Nicht erforderlich',
        'Bereich': ', '.join(groups.get(value, str(value)) for value in group_values),
        'Status': str(getattr(shift, 'get_status_display', lambda: getattr(shift, 'status', ''))()),
    }


def _shift_change_rows(before, after):
    return [
        {'field': field, 'before': before.get(field, ''), 'after': after.get(field, '')}
        for field in before.keys()
        if before.get(field, '') != after.get(field, '')
    ]


def _notify_open_shift_available_async(shift, reason):
    """Keep OpenShift publication responsive while preserving delivery."""
    shift_id = str(shift.pk)

    def enqueue():
        try:
            from .tasks import send_open_shift_notifications
            send_open_shift_notifications.delay(shift_id, reason)
        except Exception:
            # Broker problems must not drop an operational notification.
            notify_open_shift_available(shift, reason)

    # Django executes on_commit callbacks synchronously before the request can
    # return. A slow/unreachable Celery broker must not make publishing or
    # assigning an OpenShift look stuck after the database change has committed.
    transaction.on_commit(
        lambda: Thread(target=enqueue, name=f'aplus-open-shift-enqueue-{shift_id[:8]}', daemon=True).start()
    )


class StaffingShiftViewSet(viewsets.ModelViewSet):
    queryset = Shift.objects.all()
    serializer_class = ShiftApiSerializer
    permission_classes = [IsAuthenticated]
    filterset_fields = ['status', 'client', 'location', 'position', 'order']
    ordering_fields = ['starts_at', 'ends_at', 'created_at']
    search_fields = ['client__name', 'location__name', 'location__address', 'position__name', 'order__title', 'notes', 'event_number']

    def base_queryset(self):
        return Shift.objects.select_related('order', 'client', 'location', 'position').annotate(
            filled_count=Count('slots', filter=Q(slots__status=ShiftSlot.Status.CLAIMED, slots__worker__isnull=False), distinct=True),
            open_count=Count('slots', filter=Q(slots__status=ShiftSlot.Status.OPEN, slots__worker__isnull=True), distinct=True),
        ).order_by('starts_at')

    def get_queryset(self):
        user = self.request.user
        qs = self.base_queryset()
        if user.role in {User.Role.ADMIN, User.Role.MANAGER}:
            return qs
        if user.role == User.Role.WORKER:
            return qs.filter(Q(slots__worker=user.worker_profile, slots__status='claimed') | Q(status=Shift.Status.PUBLISHED, slots__status='open')).distinct()
        from .client_portal_access import get_client_portal_access, is_read_only_client
        if is_read_only_client(user):
            from .client_portal_views import _restricted_schedule
            access, company = get_client_portal_access(user)
            return _restricted_schedule(qs.filter(client=company), access)
        return qs.filter(client__contacts=user).distinct()

    def paginate_queryset(self, queryset):
        from .client_portal_access import is_read_only_client
        if is_read_only_client(self.request.user):
            return None
        return super().paginate_queryset(queryset)

    def get_permissions(self):
        if self.action in {'create', 'update', 'partial_update', 'destroy', 'publish', 'assign'}:
            return [IsAdminOrManager()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        with transaction.atomic():
            obj = serializer.save(worker=None, is_open=False)
            ensure_slots(obj)
            assigned_in_request = 'workers' in self.request.data
            if assigned_in_request:
                result = self.assign(self.request, pk=obj.pk, _internal=True)
                if result.status_code >= 400:
                    from rest_framework.exceptions import ValidationError
                    raise ValidationError(result.data)
                obj.refresh_from_db()
            if obj.status == Shift.Status.PUBLISHED and not assigned_in_request:
                ensure_shift_publish_allowed(obj)
                obj.published_at = timezone.now()
                obj.save(update_fields=['published_at', 'updated_at'])
                refresh_shift_state(obj)
            audit(self.request, 'staffing_demand.created', obj, {'required_count': obj.required_count})
        if obj.status == Shift.Status.PUBLISHED and not assigned_in_request:
            _notify_open_shift_available_async(obj, 'created')

    def perform_update(self, serializer):
        previous_status = serializer.instance.status
        previous_confirmation_required = bool(serializer.instance.confirmation_required)
        before = _shift_change_snapshot(serializer.instance)
        with transaction.atomic():
            obj = serializer.save(worker=None)
            ensure_slots(obj)
            if obj.status == Shift.Status.PUBLISHED:
                ensure_shift_publish_allowed(obj)
                if not obj.published_at:
                    obj.published_at = timezone.now()
                    obj.save(update_fields=['published_at', 'updated_at'])
            if previous_confirmation_required != bool(obj.confirmation_required):
                now = timezone.now()
                accepted_sources = {'admin_assignment', 'worker_claim', 'approved_pickup', 'admin_approved_transfer'}
                for slot in claimed_slots(obj).select_related('worker__user'):
                    requires_confirmation = bool(obj.confirmation_required) and slot.source not in accepted_sources
                    if requires_confirmation:
                        slot.confirmation_status = ShiftSlot.ConfirmationStatus.PENDING
                        slot.confirmation_requested_at = now
                        slot.confirmation_decided_at = None
                        Notification.objects.create(
                            user=slot.worker.user,
                            kind=f'shift-confirmation-required-{slot.id}-{int(now.timestamp())}',
                            title='Schicht bestätigen',
                            body=f'{timezone.localtime(obj.starts_at):%d.%m.%Y %H:%M} · {obj.location.name}',
                            action_url=f'/schedule?missing_shift={obj.id}',
                        )
                    else:
                        slot.confirmation_status = ShiftSlot.ConfirmationStatus.CONFIRMED
                        slot.confirmation_requested_at = None
                        slot.confirmation_decided_at = now
                    slot.save(update_fields=['confirmation_status', 'confirmation_requested_at', 'confirmation_decided_at', 'updated_at'])
            refresh_shift_state(obj)
            after = _shift_change_snapshot(obj)
            changes = _shift_change_rows(before, after)
            audit(self.request, 'staffing_demand.updated', obj, {
                'required_count': obj.required_count,
                'confirmation_required': obj.confirmation_required,
                'changes': changes,
            })
            if changes:
                notify_claimed_workers_shift_changed(
                    obj,
                    title='Schicht geändert',
                    reason='updated',
                    changes=changes,
                )
        if previous_status != Shift.Status.PUBLISHED and obj.status == Shift.Status.PUBLISHED:
            _notify_open_shift_available_async(obj, 'updated-published')

    def perform_destroy(self, instance):
        notify_claimed_workers_shift_changed(instance, title='Schicht entfernt', reason='deleted')
        audit(self.request, 'staffing_demand.deleted', instance)
        instance.delete()

    def _list_response(self, qs):
        page = self.paginate_queryset(qs)
        data = self.get_serializer(page if page is not None else qs, many=True).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    @action(detail=True, methods=['get'])
    def changes(self, request, pk=None):
        shift = self.get_object()
        if request.user.role == User.Role.WORKER:
            if not ShiftSlot.objects.filter(
                shift=shift,
                worker=request.user.worker_profile,
                status=ShiftSlot.Status.CLAIMED,
            ).exists():
                return Response({'detail': 'Änderungen sind nur für eigene Schichten sichtbar.'}, status=403)

        logs = AuditLog.objects.filter(
            object_type='Shift',
            object_id=str(shift.id),
            action='staffing_demand.updated',
        ).select_related('actor').order_by('-created_at')[:30]

        history = []
        for item in logs:
            changes = (item.metadata or {}).get('changes') or []
            if not changes:
                continue
            history.append({
                'id': str(item.id),
                'created_at': item.created_at,
                'actor': (
                    item.actor.get_full_name() or item.actor.email
                    if item.actor_id else 'Administration'
                ),
                'changes': changes,
            })
        return Response(history)

    @staticmethod
    def _expand_available_slot_cards(serialized_shifts):
        """Compatibility for installed clients that draw one card per API row.

        Old mobile binaries cannot expand the Shift's slot_cards themselves.
        Expose each open slot as a distinct display row, preserving the
        canonical parent Shift ID in source_shift_id for updated web clients.
        """
        result = []
        for shift in serialized_shifts:
            parent_id = str(shift['id'])
            for slot in shift.get('slot_cards') or []:
                if slot.get('status') != ShiftSlot.Status.OPEN or not slot.get('is_open'):
                    continue
                slot_id = str(slot['id'])
                result.append({
                    **shift,
                    'id': slot_id,
                    'source_shift_id': parent_id,
                    '_open_slot_id': slot_id,
                    '_available_open_slot': True,
                    'slot_cards': [slot],
                    'open_count': 1,
                    'filled_count': 0,
                })
        return result

    @staticmethod
    def _resolve_open_slot_claim_id(pk, worker):
        """Map old mobile slot-card UUIDs to Shift UUIDs without changing DB."""
        if Shift.objects.filter(pk=pk).exists():
            return pk, None
        slot = ShiftSlot.objects.select_related('shift').filter(pk=pk).first()
        if slot is None:
            return pk, None
        if (
            slot.status != ShiftSlot.Status.OPEN
            or slot.worker_id is not None
            or slot.shift.status != Shift.Status.PUBLISHED
        ):
            raise ValueError('Diese OpenShift Position ist nicht mehr verfügbar.')
        if not shift_visible_to_worker(slot.shift, worker):
            raise ValueError('Diese OpenShift ist für dich nicht freigegeben.')
        return slot.shift_id, slot.pk

    @action(detail=False, methods=['get'])
    def available(self, request):
        if request.user.role != User.Role.WORKER:
            return Response({'detail': 'Nur Mitarbeiter können verfügbare Schichten abrufen.'}, status=403)
        worker = request.user.worker_profile
        qs = self.filter_queryset(self.base_queryset().filter(
            status=Shift.Status.PUBLISHED, starts_at__gte=timezone.now(),
            slots__status=ShiftSlot.Status.OPEN, slots__worker__isnull=True,
        ).exclude(slots__worker=worker).distinct())
        visible = [shift for shift in qs if shift_visible_to_worker(shift, worker)]
        page = self.paginate_queryset(visible)
        serialized = self.get_serializer(page if page is not None else visible, many=True).data
        cards = self._expand_available_slot_cards(serialized)
        return self.get_paginated_response(cards) if page is not None else Response(cards)

    @action(detail=False, methods=['get'])
    def mine(self, request):
        if request.user.role != User.Role.WORKER:
            return Response({'detail': 'Nur Mitarbeiter können eigene Schichten abrufen.'}, status=403)
        qs = self.filter_queryset(self.base_queryset().filter(
            slots__worker=request.user.worker_profile, slots__status='claimed'
        ).distinct())
        return self._list_response(qs)

    @action(detail=True, methods=['post'], permission_classes=[IsAdminOrManager])
    def publish(self, request, pk=None):
        shift = self.get_object()
        was_published = shift.status == Shift.Status.PUBLISHED
        with transaction.atomic():
            ensure_slots(shift)
            ensure_shift_publish_allowed(shift)
            shift.status = Shift.Status.PUBLISHED
            shift.published_at = timezone.now()
            shift.save(update_fields=['status', 'published_at', 'updated_at'])
            refresh_shift_state(shift)
        audit(request, 'staffing_demand.published', shift)
        if not was_published:
            _notify_open_shift_available_async(shift, 'publish')
        return Response(self.get_serializer(self.base_queryset().get(pk=shift.pk)).data)

    @action(detail=True, methods=['post'], permission_classes=[IsAdminOrManager])
    def assign(self, request, pk=None, *, _internal=False):
        raw_workers = request.data.get('workers')
        if raw_workers is None:
            single = request.data.get('worker')
            raw_workers = [single] if single else []
        if not isinstance(raw_workers, list):
            return Response({'detail': 'workers muss eine Liste von Mitarbeiter-IDs sein.'}, status=400)

        requested_ids = []
        for worker_id in raw_workers:
            value = str(worker_id or '').strip()
            if value and value not in requested_ids:
                requested_ids.append(value)
        publish_remaining = request.data.get('publish_remaining', True) not in (False, 'false', '0', 0)

        with transaction.atomic():
            shift = Shift.objects.select_for_update().select_related('location', 'position').get(pk=pk)
            was_published = shift.status == Shift.Status.PUBLISHED
            ensure_slots(shift)
            if len(requested_ids) > int(shift.required_count or 1):
                return Response({'detail': f'Es können höchstens {shift.required_count} Mitarbeiter zugewiesen werden.'}, status=400)

            workers = list(
                WorkerProfile.objects.select_related('user').filter(
                    pk__in=requested_ids,
                    active=True,
                    user__is_active=True,
                ).exclude(user__email__iendswith=SYNTHETIC_MIGRATION_EMAIL_SUFFIX)
            )
            worker_by_id = {str(worker.pk): worker for worker in workers}
            missing = [worker_id for worker_id in requested_ids if worker_id not in worker_by_id]
            if missing:
                return Response({'detail': 'Mindestens ein ausgewählter Mitarbeiter ist nicht aktiv, nur ein Migrationsdatensatz oder wurde nicht gefunden.'}, status=400)
            desired_workers = [worker_by_id[worker_id] for worker_id in requested_ids]

            current_slots = list(claimed_slots(shift).select_for_update().select_related('worker__user'))
            current_by_worker = {str(slot.worker_id): slot for slot in current_slots if slot.worker_id}

            # Validate every newly assigned worker against availability, overlap and
            # working-time rules before mutating any slot.
            try:
                for worker in desired_workers:
                    if str(worker.pk) not in current_by_worker:
                        ensure_worker_can_claim(worker, shift)
            except Exception as exc:
                detail = getattr(exc, 'detail', str(exc))
                detail = detail[0] if isinstance(detail, list) else detail
                # The admin is not the worker being assigned. Give the selected
                # employee's name rather than telling the admin "Du hast".
                worker_name = worker.user.get_full_name() or worker.user.email or worker.employee_number
                error_message = str(detail)
                if error_message == 'Du hast in diesem Zeitraum bereits eine Schicht.':
                    error_message = f'{worker_name} hat in diesem Zeitraum bereits eine andere Schicht.'
                elif error_message.startswith('Du ') or error_message.startswith('Dir '):
                    error_message = f'Zuweisung für {worker_name} nicht möglich: {error_message}'
                return Response({'detail': error_message}, status=400)

            desired_ids = {str(worker.pk) for worker in desired_workers}
            now = timezone.now()
            for slot in current_slots:
                if str(slot.worker_id) in desired_ids:
                    slot.confirmation_status = ShiftSlot.ConfirmationStatus.CONFIRMED
                    slot.confirmation_requested_at = None
                    slot.confirmation_decided_at = now
                    slot.save(update_fields=['confirmation_status', 'confirmation_requested_at', 'confirmation_decided_at', 'updated_at'])
            for slot in current_slots:
                if str(slot.worker_id) not in desired_ids:
                    released_user = slot.worker.user if slot.worker_id else None
                    if released_user:
                        notify_worker_shift_event(released_user, shift, 'Schicht aus deinem Dienstplan entfernt', 'admin-release')
                    slot.worker = None
                    slot.status = ShiftSlot.Status.OPEN
                    slot.source = 'admin_release'
                    slot.released_at = timezone.now()
                    slot.confirmation_status = ShiftSlot.ConfirmationStatus.CONFIRMED
                    slot.confirmation_requested_at = None
                    slot.confirmation_decided_at = None
                    slot.save(update_fields=['worker', 'status', 'source', 'released_at', 'confirmation_status', 'confirmation_requested_at', 'confirmation_decided_at', 'updated_at'])

            newly_assigned = []
            for worker in desired_workers:
                if str(worker.pk) in current_by_worker:
                    continue
                slot = ShiftSlot.objects.select_for_update().filter(
                    shift=shift,
                    status=ShiftSlot.Status.OPEN,
                    worker__isnull=True,
                ).order_by('created_at').first()
                if not slot:
                    return Response({'detail': 'Für diese Schicht ist kein freier Platz mehr vorhanden.'}, status=400)
                slot.worker = worker
                slot.status = ShiftSlot.Status.CLAIMED
                slot.source = 'admin_assignment'
                now = timezone.now()
                slot.claimed_at = now
                slot.released_at = None
                slot.confirmation_status = ShiftSlot.ConfirmationStatus.CONFIRMED
                slot.confirmation_requested_at = None
                slot.confirmation_decided_at = now
                slot.save(update_fields=['worker', 'status', 'source', 'claimed_at', 'released_at', 'confirmation_status', 'confirmation_requested_at', 'confirmation_decided_at', 'updated_at'])
                newly_assigned.append((slot, worker))

            free_count = open_slots(shift).count()
            if free_count == 0:
                shift.status = Shift.Status.CONFIRMED
            elif publish_remaining:
                ensure_shift_publish_allowed(shift)
                shift.status = Shift.Status.PUBLISHED
                shift.published_at = shift.published_at or timezone.now()
            else:
                shift.status = Shift.Status.DRAFT
            shift.save(update_fields=['status', 'published_at', 'updated_at'])
            refresh_shift_state(shift)

            for slot, worker in newly_assigned:
                Notification.objects.get_or_create(
                    user=worker.user,
                    kind=f'shift-admin-assigned-{slot.id}',
                    defaults={
                        'title': 'Neue Schicht zugeteilt',
                        'body': f'{timezone.localtime(shift.starts_at):%d.%m.%Y %H:%M} – {shift.location.name}',
                        'action_url': '/schedule',
                    },
                )
            audit(request, 'shift.admin_assigned', shift, {
                'workers': requested_ids,
                'publish_remaining': publish_remaining,
            })
            # Already-published OpenShifts have already notified eligible workers.
            # Legacy clients may still POST an empty assignment after create; do not fan out again.
            if not was_published and free_count > 0 and shift.status == Shift.Status.PUBLISHED:
                _notify_open_shift_available_async(shift, 'assignment')

        if _internal:
            return Response({'id': str(shift.pk)})
        return Response(self.get_serializer(self.base_queryset().get(pk=shift.pk)).data)

    @action(detail=True, methods=['post'])
    def confirmation(self, request, pk=None):
        next_status = str(request.data.get('status', '')).strip().lower()
        allowed = {
            ShiftSlot.ConfirmationStatus.PENDING,
            ShiftSlot.ConfirmationStatus.CONFIRMED,
            ShiftSlot.ConfirmationStatus.REJECTED,
        }
        if next_status not in allowed:
            return Response({'detail': 'status muss pending, confirmed oder rejected sein.'}, status=400)

        with transaction.atomic():
            shift = Shift.objects.select_for_update().select_related('location', 'position').get(pk=pk)
            if not shift.confirmation_required:
                return Response({'detail': 'Für diese Schicht ist keine Bestätigung erforderlich.'}, status=400)

            if request.user.role == User.Role.WORKER:
                if next_status == ShiftSlot.ConfirmationStatus.PENDING:
                    return Response({'detail': 'Mitarbeiter können nur bestätigen oder ablehnen.'}, status=400)
                slot = ShiftSlot.objects.select_for_update().select_related('worker__user').filter(
                    shift=shift, worker=request.user.worker_profile, status=ShiftSlot.Status.CLAIMED
                ).first()
                if not slot:
                    return Response({'detail': 'Keine zugewiesene Schicht gefunden.'}, status=404)
                actor_is_worker = True
            elif request.user.role in {User.Role.ADMIN, User.Role.MANAGER}:
                slot_id = str(request.data.get('slot_id', '')).strip()
                slot = ShiftSlot.objects.select_for_update().select_related('worker__user').filter(
                    pk=slot_id, shift=shift, status=ShiftSlot.Status.CLAIMED, worker__isnull=False
                ).first()
                if not slot:
                    return Response({'detail': 'Zuweisung wurde nicht gefunden.'}, status=404)
                actor_is_worker = False
            else:
                return Response({'detail': 'Keine Berechtigung für Schichtbestätigungen.'}, status=403)

            now = timezone.now()
            slot.confirmation_status = next_status
            if next_status == ShiftSlot.ConfirmationStatus.PENDING:
                slot.confirmation_requested_at = now
                slot.confirmation_decided_at = None
            else:
                slot.confirmation_requested_at = slot.confirmation_requested_at or now
                slot.confirmation_decided_at = now
            slot.save(update_fields=['confirmation_status', 'confirmation_requested_at', 'confirmation_decided_at', 'updated_at'])

            label = slot.get_confirmation_status_display()
            if actor_is_worker:
                for admin in User.objects.filter(role__in=[User.Role.ADMIN, User.Role.MANAGER], is_active=True):
                    Notification.objects.create(
                        user=admin,
                        kind=f'shift-confirmation-response-{slot.id}-{next_status}-{int(now.timestamp())}',
                        title=f'Schicht {label.lower()}',
                        body=f'{slot.worker.user.get_full_name() or slot.worker.user.email} · {timezone.localtime(shift.starts_at):%d.%m.%Y %H:%M} · {shift.location.name}',
                        action_url='/schedule',
                    )
            else:
                Notification.objects.create(
                    user=slot.worker.user,
                    kind=f'shift-confirmation-admin-{slot.id}-{next_status}-{int(now.timestamp())}',
                    title='Schichtbestätigung aktualisiert',
                    body=f'{label} · {timezone.localtime(shift.starts_at):%d.%m.%Y %H:%M} · {shift.location.name}',
                    action_url='/schedule',
                )
            audit(request, 'shift.confirmation_changed', shift, {
                'slot': str(slot.id),
                'worker': str(slot.worker_id),
                'status': next_status,
            })

        return Response(self.get_serializer(self.base_queryset().get(pk=pk)).data)

    @action(detail=True, methods=['post'])
    def claim(self, request, pk=None):
        if request.user.role != User.Role.WORKER:
            return Response({'detail': 'Nur Mitarbeiter können eine offene Schicht übernehmen.'}, status=403)
        worker = request.user.worker_profile
        try:
            shift_id, selected_slot_id = self._resolve_open_slot_claim_id(pk, worker)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=400)
        policy = get_policy()
        if policy.pickup_approval_required:
            try:
                shift = Shift.objects.select_related('location', 'position').get(pk=shift_id)
                if shift.status != Shift.Status.PUBLISHED:
                    return Response({'detail': 'Diese Schicht ist nicht zur Übernahme veröffentlicht.'}, status=400)
                ensure_slots(shift)
                ensure_worker_can_claim(worker, shift)
                available_slots = shift.slots.filter(status=ShiftSlot.Status.OPEN, worker__isnull=True)
                if selected_slot_id:
                    available_slots = available_slots.filter(pk=selected_slot_id)
                if not available_slots.exists():
                    return Response({'detail': 'Diese Schicht ist bereits vollständig besetzt.'}, status=400)
                pickup, created = ShiftPickupRequest.objects.get_or_create(
                    shift=shift, worker=worker, status=ShiftPickupRequest.Status.PENDING
                )
                if created:
                    for admin in User.objects.filter(role__in=[User.Role.ADMIN, User.Role.MANAGER], is_active=True):
                        Notification.objects.create(
                            user=admin, kind=f'pickup-request-{pickup.id}', title='Schichtübernahme prüfen',
                            body=f'{request.user.get_full_name() or request.user.email} · {timezone.localtime(shift.starts_at):%d.%m.%Y %H:%M} · {shift.location.name}',
                            action_url='/operations',
                        )
                    audit(request, 'shift.pickup_requested', shift, {'request_id': str(pickup.id)})
                return Response({'pending_approval': True, 'request_id': str(pickup.id), 'created': created}, status=202)
            except Exception as exc:
                detail = getattr(exc, 'detail', str(exc))
                detail = detail[0] if isinstance(detail, list) else detail
                return Response({'detail': str(detail)}, status=400)
        try:
            slot = claim_shift(shift_id, worker, preferred_slot_id=selected_slot_id)
        except Exception as exc:
            detail = getattr(exc, 'detail', str(exc))
            detail = detail[0] if isinstance(detail, list) else detail
            return Response({'detail': str(detail)}, status=400)
        Notification.objects.get_or_create(
            user=request.user, kind=f'shift-claimed-{slot.id}',
            defaults={'title': 'Schicht übernommen', 'body': f'{slot.shift.starts_at:%d.%m.%Y %H:%M} – {slot.shift.location.name}', 'action_url': '/schedule'},
        )
        notify_admins_shift_claimed(slot)
        audit(request, 'shift.claimed', slot.shift, {'slot': str(slot.id)})
        return Response(self.get_serializer(self.base_queryset().get(pk=shift_id)).data)

    @action(detail=True, methods=['post'])
    def release(self, request, pk=None):
        if request.user.role != User.Role.WORKER:
            return Response({'detail': 'Nur Mitarbeiter können eine eigene Schicht freigeben.'}, status=403)
        try:
            slot = release_shift(pk, request.user.worker_profile)
        except Exception as exc:
            detail = getattr(exc, 'detail', str(exc))
            detail = detail[0] if isinstance(detail, list) else detail
            return Response({'detail': str(detail)}, status=400)
        audit(request, 'shift.released_to_pool', slot.shift, {'slot': str(slot.id)})
        return Response(self.get_serializer(self.base_queryset().get(pk=pk)).data)
