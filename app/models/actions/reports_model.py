from datetime import datetime
from mongoengine import (
    Document,
    EmbeddedDocument,
    StringField,
    ListField,
    EmailField,
    DateTimeField,
    DictField,
    IntField,
    EmbeddedDocumentField,
    ReferenceField,
)


class ReportTrigger(EmbeddedDocument):
    """Describes how a report was initiated."""

    type = StringField(choices=["manual", "schedule", "event", "api"], required=True)
    schedule_cron = StringField()
    event_name = StringField()
    event_payload = DictField()
    initiated_by = EmailField()
    context = DictField()


class ReportAsset(EmbeddedDocument):
    """Optional generated artifacts besides inline HTML (e.g., PDF, CSV)."""

    kind = StringField(choices=["pdf", "html", "image", "csv", "xlsx", "other"], required=True)
    s3_key = StringField()
    url = StringField()
    size_bytes = IntField()
    mime_type = StringField()


class Report(Document):
    """Primary report document capturing inputs, rendering, and delivery metadata."""

    # Identity
    title = StringField(required=True)

    # How the report was triggered
    trigger = EmbeddedDocumentField(ReportTrigger, required=True)

    # Who receives the report
    recipients = ListField(EmailField(), default=list)

    # Layout YAML used to render (inline or stored reference)
    layout_yaml = StringField()
    layout_yaml_s3_key = StringField()

    # Data used during rendering
    data_json = DictField(default=dict)

    # Rendered HTML (inline or stored reference)
    html = StringField()
    html_s3_key = StringField()

    # Optional generated assets (PDF, CSV, etc.)
    assets = ListField(EmbeddedDocumentField(ReportAsset), default=list)

    # References (optional)
    template_id = StringField()
    template_name = StringField()
    pipeline = ReferenceField('Pipeline')
    entity_id = StringField()

    # Lifecycle and status
    status = StringField(
        choices=["draft", "queued", "generating", "ready", "sent", "failed"],
        default="draft",
    )
    error_message = StringField()

    # Timestamps
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    sent_at = DateTimeField()

    meta = {
        'collection': 'reports',
        'indexes': [
            'entity_id',
            'pipeline',
            'status',
            'created_at',
            'title',
            { 'fields': ['trigger.type'] },
        ],
    }

    def save(self, *args, **kwargs):  # noqa: D401
        """Update timestamps and persist the report."""
        self.updated_at = datetime.now()
        return super(Report, self).save(*args, **kwargs)


