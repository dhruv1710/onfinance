from mongoengine import *
from datetime import datetime


class DeliveryAttempt(EmbeddedDocument):
    """Single delivery attempt details for a notification."""
    started_at = DateTimeField()
    completed_at = DateTimeField()
    provider = StringField()  # e.g., ses, slack, twilio
    request = DictField()     # payload sent to provider
    response = DictField()    # provider response/raw
    success = BooleanField(default=False)
    error_message = StringField()


class Notification(Document):
    """Outbox/queue item representing a sendable notification event."""
    # Context
    pipeline = ReferenceField('Pipeline')
    entity_id = StringField()
    correlation = DictField()  # e.g., {"finding_id": "...", "checklist_run_id": "..."}

    # Audience & content
    recipients = ListField(StringField())  # emails or user ids
    channel = StringField(choices=["email", "slack", "sms", "in_app"], required=True)
    template_id = StringField()
    variables = DictField(default={})

    # Delivery state
    status = StringField(choices=["queued", "sending", "sent", "failed", "cancelled"], default="queued")
    scheduled_at = DateTimeField()
    sent_at = DateTimeField()
    attempt_count = IntField(default=0)
    max_attempts = IntField(default=3)
    next_retry_at = DateTimeField()
    last_error = StringField()
    attempts = ListField(EmbeddedDocumentField(DeliveryAttempt), default=list)

    # Control & audit
    dedupe_key = StringField(unique=True)  # hash for idempotency
    metadata = DictField(default={})
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

    meta = {
        'indexes': [
            'status',
            'scheduled_at',
            'sent_at',
            'channel',
            'created_at',
            {'fields': ['dedupe_key'], 'unique': True},
        ]
    }


class NotificationPreference(Document):
    """Per-user notification preferences and routing settings."""
    user_id = StringField(required=True)
    pipeline = ReferenceField('Pipeline')
    enabled = BooleanField(default=True)
    channels_allowed = ListField(StringField(choices=["email", "slack", "sms", "in_app"]), default=list)
    frequency = StringField(choices=["immediate", "digest_daily", "digest_weekly", "on_change"], default="immediate")
    is_active = BooleanField(default=True)
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

    meta = {
        'indexes': [
            {'fields': ['user_id', 'pipeline'], 'unique': True},
            'updated_at'
        ]
    }


class NotificationRule(Document):
    """Rules that define when and how notifications are generated."""
    pipeline = ReferenceField('Pipeline', required=True)
    name = StringField(required=True)
    enabled = BooleanField(default=True)
    event_type = StringField(required=True)  # e.g., "finding_created"
    conditions = DictField(default={})       # e.g., {"severity": {"$in": ["high", "critical"]}}
    throttle_window_s = IntField(default=0)
    dedupe_fields = ListField(StringField(), default=list)  # used to build dedupe_key
    channels = ListField(StringField(choices=["email", "slack", "sms", "in_app"]), default=list)
    template_id = StringField()
    severity = StringField(choices=["low", "medium", "high", "critical"], default="medium")
    topic = StringField()
    recipients = ListField(StringField(), default=list)     # static; or compute dynamically
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

    meta = {
        'indexes': [
            ('pipeline', 'enabled'),
            'event_type',
            'updated_at'
        ]
    }


class NotificationTemplate(Document):
    """Reusable template for channel-specific notification content."""
    key = StringField(required=True)
    version = IntField(required=True)
    channel = StringField(choices=["email", "slack", "sms", "in_app"], required=True)
    body_tpl = StringField(required=True)
    variables_required = ListField(StringField(), default=list)
    locale = StringField(default="en")
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

    meta = {
        'indexes': [
            {'fields': ['key', 'version', 'channel'], 'unique': True}
        ]
    }


