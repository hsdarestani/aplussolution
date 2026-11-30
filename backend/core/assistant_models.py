from django.db import models

from .models import TimestampedModel, User


class AssistantConfiguration(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    enabled = models.BooleanField(default=False)
    allow_managers = models.BooleanField(default=False)
    model = models.CharField(max_length=80, blank=True)


class AssistantConversation(TimestampedModel):
    owner = models.ForeignKey(User, on_delete=models.CASCADE)
    title = models.CharField(max_length=120, default='Neues Gespräch')

    class Meta:
        indexes = [models.Index(fields=['owner', '-updated_at'], name='assistant_owner_recent')]


class AssistantTurn(TimestampedModel):
    conversation = models.ForeignKey(AssistantConversation, related_name='turns', on_delete=models.CASCADE)
    question = models.CharField(max_length=1000)
    state = models.CharField(max_length=16, default='running')
    plan = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [models.Index(fields=['conversation', '-created_at'], name='assistant_turn_recent')]


class AssistantUsage(TimestampedModel):
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    operation = models.CharField(max_length=32)
    tool = models.CharField(max_length=40, blank=True)
    outcome = models.CharField(max_length=24, default='running')
    model = models.CharField(max_length=80, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=['actor', '-created_at'], name='assistant_usage_actor'),
            models.Index(fields=['-created_at'], name='assistant_usage_recent'),
        ]
