from datetime import datetime
from mongoengine import (
    Document,
    EmbeddedDocument,
    StringField,
    ListField,
    DateTimeField,
    DictField,
    IntField,
    BooleanField,
    EmbeddedDocumentField,
    ReferenceField,
)


class ActionTrigger(EmbeddedDocument):
    """Describes how an API action was initiated."""

    type = StringField(choices=["manual", "schedule", "event", "api"], required=True)
    schedule_cron = StringField()
    event_name = StringField()
    event_payload = DictField()
    initiated_by = StringField()  # email or user id
    context = DictField()


class AuthorizationConfig(EmbeddedDocument):
    """Flexible authorization config for API actions."""

    auth_type = StringField(choices=["none", "api_key", "bearer", "basic", "custom"], default="none")
    config = DictField(default=dict)


class APICallAttempt(EmbeddedDocument):
    """Single API request/response attempt."""

    started_at = DateTimeField()
    completed_at = DateTimeField()
    request = DictField(default=dict)   # {method, url, headers, params, body}
    response = DictField(default=dict)  # raw provider response
    status_code = IntField()
    success = BooleanField(default=False)
    error_message = StringField()
    latency_ms = IntField()


class APIAction(Document):
    """Represents an executable API action with input/output and execution logs."""

    # Context
    name = StringField()
    pipeline = ReferenceField('Pipeline')
    entity_id = StringField()
    correlation = DictField(default=dict)

    # 1) Trigger
    trigger = EmbeddedDocumentField(ActionTrigger, required=True)

    # 2) API path (+ base) and 3) Request method
    api_base_url = StringField()
    api_path = StringField(required=True)
    method = StringField(choices=["GET", "POST", "PUT", "DELETE", "PATCH"], default="GET", required=True)

    # Request composition
    headers = DictField(default=dict)
    query_params = DictField(default=dict)

    # 4) Authorization
    authorization = EmbeddedDocumentField(AuthorizationConfig)

    # 6) Input structure
    input_schema = DictField(default=dict)
    input_payload = DictField(default=dict)

    # 5) Structured output
    output_schema = DictField(default=dict)
    structured_output = DictField(default=dict)

    # 7) Logs and execution state
    status = StringField(choices=["queued", "executing", "succeeded", "failed", "cancelled"], default="queued")
    scheduled_at = DateTimeField()
    started_at = DateTimeField()
    completed_at = DateTimeField()
    attempt_count = IntField(default=0)
    max_attempts = IntField(default=3)
    next_retry_at = DateTimeField()
    last_error = StringField()
    attempts = ListField(EmbeddedDocumentField(APICallAttempt), default=list)

    # Timestamps
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

    meta = {
        'collection': 'api_actions',
        'indexes': [
            'status',
            'created_at',
            'scheduled_at',
            'method',
            'api_path',
            'pipeline',
            { 'fields': ['authorization.auth_type'] },
        ],
    }

    def save(self, *args, **kwargs):  # noqa: D401
        """Update timestamps and persist the API action."""
        self.updated_at = datetime.now()
        return super(APIAction, self).save(*args, **kwargs)


