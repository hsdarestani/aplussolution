from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
from time import monotonic
from uuid import uuid5

from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import Avg, Count, Sum
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, Throttled, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import assistant_agent as agent, assistant_data as data, assistant_intent as intent, assistant_reporting as reports
from .assistant_export import report_response
from .models import AssistantConfiguration, AssistantConversation, AssistantTurn, AssistantUsage, User
from .permissions import IsAdmin
from .services import audit

RUN_LIMIT = timedelta(seconds=60)
CONVERSATION_LIMIT = 100
TURN_LIMIT = 250
PAGE_SIZE = 50


class ConversationInput(serializers.Serializer):
    title = serializers.CharField(max_length=120)


class TurnInput(serializers.Serializer):
    id = serializers.UUIDField()
    question = serializers.CharField(max_length=1000, required=False)
    regenerate = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if ('question' in attrs) == ('regenerate' in attrs):
            raise serializers.ValidationError('Frage oder Antwort zur Wiederholung angeben.')
        return attrs


class ConfigurationInput(serializers.Serializer):
    enabled = serializers.BooleanField()
    allow_managers = serializers.BooleanField()
    model = serializers.CharField(max_length=80, allow_blank=True)

    def validate_model(self, value):
        if value and value not in intent.allowed_models():
            raise serializers.ValidationError('Dieses Modell ist serverseitig nicht freigegeben.')
        return value


def config():
    return AssistantConfiguration.objects.filter(pk=1).first() or AssistantConfiguration()


def allowed(user, configuration):
    return bool(user.is_active and not user.deletion_requested_at and configuration.enabled
                and (user.role == User.Role.ADMIN or configuration.allow_managers and user.role == User.Role.MANAGER))


def require_access(user):
    return access_context(user)[0]


def access_context(user):
    configuration = config()
    current = User.objects.filter(pk=user.pk).only('is_active', 'role', 'deletion_requested_at').first()
    if current is None or not allowed(current, configuration):
        raise PermissionDenied('Der KI-Assistent ist für diesen Zugang nicht freigegeben.')
    return configuration, current.role == User.Role.ADMIN


def visible_turns(query, administrator):
    if administrator:
        return query
    from django.db.models import Q
    return query.filter(Q(plan__admin_only__isnull=True) | Q(plan__admin_only=False))


def owned(user, pk):
    return get_object_or_404(AssistantConversation, pk=pk, owner=user)


def turn_json(turn):
    plan = {key: value for key, value in turn.plan.items() if key in {'tool', *intent.FIELDS}}
    return {'id': str(turn.pk), 'question': turn.question, 'state': turn.state, 'plan': plan,
            'result': turn.result, 'created_at': turn.created_at.isoformat()}


def conversation_json(conversation):
    return {'id': str(conversation.pk), 'title': conversation.title,
            'updated_at': conversation.updated_at.isoformat()}


def no_store(response):
    response['Cache-Control'] = 'private, no-store'
    return response


def page_number(request):
    try:
        page = int(request.query_params.get('page', '1'))
    except ValueError as exc:
        raise ValidationError({'page': 'Ungültige Seite.'}) from exc
    if not 1 <= page <= 501:
        raise ValidationError({'page': 'Ungültige Seite.'})
    return page


def reserve_usage(user, operation, per_minute):
    # PostgreSQL serializes reservations by actor across all web workers.
    User.objects.select_for_update().only('id').get(pk=user.pk)
    recent = AssistantUsage.objects.filter(actor=user, operation=operation,
                                          created_at__gte=timezone.now() - timedelta(minutes=1))
    if recent.count() >= per_minute:
        raise Throttled(wait=60)
    return AssistantUsage.objects.create(actor=user, operation=operation)


def complete_usage(usage, started, outcome, *, tool='', model='', tokens=(0, 0)):
    AssistantUsage.objects.filter(pk=usage.pk).update(
        outcome=outcome, tool=tool, model=model, input_tokens=tokens[0],
        output_tokens=tokens[1], latency_ms=max(0, round((monotonic() - started) * 1000)),
    )


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def status(request):
    return no_store(Response({'enabled': allowed(request.user, config())}))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def conversations(request):
    require_access(request.user)
    query = AssistantConversation.objects.filter(owner=request.user).order_by('-updated_at', 'pk')
    if request.method == 'GET':
        return no_store(Response({'conversations': [conversation_json(item) for item in query[:CONVERSATION_LIMIT]]}))
    with transaction.atomic():
        User.objects.select_for_update().only('id').get(pk=request.user.pk)
        if query.count() >= CONVERSATION_LIMIT:
            raise ValidationError('Das Gesprächslimit ist erreicht. Löschen Sie ein älteres Gespräch.')
        conversation = query.create(owner=request.user)
    return no_store(Response(conversation_json(conversation), status=201))


@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def conversation(request, pk):
    _, administrator = access_context(request.user)
    item = owned(request.user, pk)
    if request.method == 'DELETE':
        item.delete()
        return no_store(Response(status=204))
    if request.method == 'PATCH':
        form = ConversationInput(data=request.data)
        form.is_valid(raise_exception=True)
        item.title = form.validated_data['title']
        item.save(update_fields=['title', 'updated_at'])
        return no_store(Response(conversation_json(item)))
    item.turns.filter(state='running', created_at__lt=timezone.now() - RUN_LIMIT).update(state='error')
    offset = (page_number(request) - 1) * PAGE_SIZE
    recent = list(visible_turns(item.turns, administrator).order_by('-created_at', '-pk')[offset:offset + PAGE_SIZE + 1])
    return no_store(Response({**conversation_json(item), 'turns': [turn_json(turn) for turn in reversed(recent[:PAGE_SIZE])],
                              'has_more': len(recent) > PAGE_SIZE}))


def stream_event(kind, **payload):
    return json.dumps({'event': kind, **payload}, ensure_ascii=False) + '\n'


def answer_stream(user, turn, usage, model, history, administrator):
    started = monotonic()
    plan = {}
    outcome = 'failed'
    result = {'status': 'error'}
    state = 'error'

    def guard():
        _, current_admin = access_context(user)
        if current_admin != administrator:
            raise PermissionDenied
        if not AssistantTurn.objects.filter(pk=turn.pk, state='running',
                                            created_at__gte=timezone.now() - RUN_LIMIT).exists():
            raise agent.Cancelled
        return current_admin

    assistant = agent.Agent(model=model, today=timezone.localdate(), history=history, guard=guard,
                            deadline=started + 54)
    try:
        yield stream_event('progress', state='interpreting')
        guard()
        yield stream_event('progress', state='reporting')
        plan, result = assistant.run(turn.question)
        guard()
        state, outcome = 'done', result['status']
    except agent.Cancelled:
        return
    except reports.ReportLimit:
        result, outcome = {'status': 'limit'}, 'limit'
    except intent.IntentError:
        result, outcome = {'status': 'provider_error'}, 'provider_error'
    except (PermissionDenied, PermissionError):
        result, outcome = {'status': 'disabled'}, 'denied'
    except DatabaseError:
        result, outcome = {'status': 'error'}, 'failed'
    finally:
        # A cancellation, deletion or expired lease wins a race with completion.
        changed = AssistantTurn.objects.filter(pk=turn.pk, state='running', created_at__gte=timezone.now() - RUN_LIMIT).update(
            state=state, result=result, plan=plan if state == 'done' else {}, updated_at=timezone.now(),
        )
        complete_usage(usage, started, outcome if changed else 'cancelled', tool=plan.get('tool', ''),
                       model=model, tokens=assistant.tokens)
    if changed:
        turn.refresh_from_db()
        yield stream_event('turn', turn=turn_json(turn))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def turns(request, pk):
    configuration, administrator = access_context(request.user)
    form = TurnInput(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    with transaction.atomic():
        # Same lock order as usage reservations in other endpoints.
        User.objects.select_for_update().only('id').get(pk=request.user.pk)
        item = get_object_or_404(AssistantConversation.objects.select_for_update(), pk=pk, owner=request.user)
        item.turns.filter(state='running', created_at__lt=timezone.now() - RUN_LIMIT).update(state='error')
        turn_id = uuid5(item.pk, str(data['id']))
        existing = item.turns.filter(pk=turn_id).first()
        if existing:
            if existing.plan.get('admin_only') and not administrator:
                raise PermissionDenied
            return no_store(Response({'turn': turn_json(existing)}))
        if AssistantTurn.objects.filter(conversation__owner=request.user, state='running',
                                        created_at__gte=timezone.now() - RUN_LIMIT).exists():
            return no_store(Response({'detail': 'Eine Antwort wird bereits erstellt.'}, status=409))
        if item.turns.count() >= TURN_LIMIT:
            raise ValidationError('Dieses Gespräch hat seine maximale Länge erreicht.')
        visible = visible_turns(item.turns, administrator)
        previous_query = visible.filter(state='done').order_by('created_at', 'pk')
        question = data.get('question')
        if data.get('regenerate'):
            target = get_object_or_404(visible.exclude(state='running'), pk=data['regenerate'])
            question = target.question
            previous_query = previous_query.filter(created_at__lt=target.created_at)
        history = list(previous_query[:TURN_LIMIT])
        AssistantConfiguration.objects.select_for_update().only('id').get(pk=1)
        in_flight = AssistantUsage.objects.filter(operation='chat', outcome='running',
                                                 created_at__gte=timezone.now() - RUN_LIMIT)
        if in_flight.count() >= settings.ADMIN_ASSISTANT_CONCURRENT_CHATS:
            raise Throttled(wait=10)
        usage = reserve_usage(request.user, 'chat', 10)
        turn = item.turns.create(pk=turn_id, question=question)
        item.save(update_fields=['updated_at'])
    response = StreamingHttpResponse(answer_stream(request.user, turn, usage, configuration.model or settings.OPENAI_MODEL,
                                                  history, administrator), content_type='application/x-ndjson')
    response['X-Accel-Buffering'] = 'no'
    return no_store(response)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def cancel(request, pk, turn_id):
    require_access(request.user)
    item = owned(request.user, pk)
    pending_id = uuid5(item.pk, str(turn_id))
    item.turns.filter(pk__in=[turn_id, pending_id], state='running').update(state='cancelled', updated_at=timezone.now())
    return no_store(Response(status=204))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def evidence(request, pk, turn_id):
    _, administrator = access_context(request.user)
    item = owned(request.user, pk)
    turn = get_object_or_404(visible_turns(item.turns, administrator), pk=turn_id, state='done')
    if turn.result.get('status') != 'ok':
        raise ValidationError('Für diese Antwort sind keine Nachweise verfügbar.')
    format_name = request.query_params.get('file')
    if format_name not in {None, 'csv', 'xlsx', 'pdf'}:
        raise ValidationError({'format': 'Unbekanntes Format.'})
    page = page_number(request)
    operation = 'export' if format_name else 'evidence'
    with transaction.atomic():
        usage = reserve_usage(request.user, operation, 5 if format_name else 20)
    started = monotonic()
    outcome = 'failed'
    try:
        with reports.query_budget():
            plans = turn.plan.get('reports') or [turn.plan]
            result = agent.combined_report([agent.Source(plan, data.read(plan, administrator)) for plan in plans])
        if access_context(request.user)[1] != administrator:
            raise PermissionDenied
        if format_name:
            if format_name == 'pdf' and len(result['rows']) > 1500:
                raise reports.ReportLimit
            response = report_response(format_name, turn.plan, result)
        else:
            rows = result['totals'] if request.query_params.get('table') == 'totals' else result['rows']
            offset = (page - 1) * PAGE_SIZE
            response = no_store(Response({'rows': rows[offset:offset + PAGE_SIZE], 'count': len(rows),
                                          'page_size': PAGE_SIZE, 'as_of': result['as_of']}))
        outcome = 'ok'
        return response
    except reports.ReportLimit:
        outcome = 'limit'
        raise ValidationError('Bericht zu groß. Zeitraum eingrenzen oder bei PDF Excel/CSV wählen.')
    except DatabaseError:
        return no_store(Response({'detail': 'Bericht konnte nicht geladen werden.'}, status=503))
    finally:
        complete_usage(usage, started, outcome, tool=turn.plan['tool'])


def estimated_cost(query):
    try:
        prices = json.loads(settings.ADMIN_ASSISTANT_PRICES)
        cost = Decimal(0)
        used = False
        for row in query.filter(operation='chat').values('model').annotate(
            tokens_in=Sum('input_tokens'), tokens_out=Sum('output_tokens'),
        ):
            if not (row['tokens_in'] or row['tokens_out']):
                continue
            rate_in, rate_out = (Decimal(str(rate)) for rate in prices[row['model']])
            if not all(rate.is_finite() and rate >= 0 for rate in (rate_in, rate_out)):
                return None
            cost += rate_in * row['tokens_in'] + rate_out * row['tokens_out']
            used = True
        return str((cost / 1_000_000).quantize(Decimal('0.000001'))) if used else None
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return None


@api_view(['GET', 'PATCH'])
@permission_classes([IsAdmin])
def configuration(request):
    if request.method == 'PATCH':
        form = ConfigurationInput(data=request.data)
        form.is_valid(raise_exception=True)
        item, _ = AssistantConfiguration.objects.update_or_create(pk=1, defaults=form.validated_data)
        audit(request, 'assistant.configuration', item, dict(form.validated_data))
    else:
        item = config()
    recent = AssistantUsage.objects.filter(created_at__gte=timezone.now() - timedelta(days=30))
    summary = recent.aggregate(requests=Count('id'), input_tokens=Sum('input_tokens', default=0),
                               output_tokens=Sum('output_tokens', default=0), average_ms=Avg('latency_ms'))
    summary['failures'] = recent.filter(outcome__in=['failed', 'provider_error', 'limit', 'denied']).count()
    summary['estimated_usd'] = estimated_cost(recent)
    return no_store(Response({'enabled': item.enabled, 'allow_managers': item.allow_managers, 'model': item.model,
                              'models': intent.allowed_models(), 'provider_configured': bool(settings.OPENAI_API_KEY),
                              'summary': summary, 'audit': list(recent.order_by('-created_at').values(
                                  'created_at', 'actor_id', 'tool', 'operation', 'outcome', 'model',
                                  'input_tokens', 'output_tokens', 'latency_ms',
                              )[:50])}))
