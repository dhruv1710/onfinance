from mongoengine import *
from datetime import datetime, timezone
from bson import ObjectId
import pytz
from typing import List


class AuditLog(Document):
    timestamp = DateTimeField(default=lambda: datetime.now(timezone.utc))  # Store in UTC
    user_email = EmailField()  # Email of the user who made the change
    done_by = DictField()  # Store complete user info including email and department
    collection_name = StringField(required=True)  # Name of the collection that was modified
    document_id = StringField(required=True)  # ID of the document that was modified
    pipeline_id = StringField()  # Store pipeline ID directly for easier filtering
    action = StringField(required=True, choices=["create", "update", "delete", "run_checklist", "update_ai_instructions", "compliance_status_change", "create_checklist_run", "update_checklist_run_status", "create_bulk_checklist_runs", "update_processing_status", "add_entity_file", "delete_entity_file", "add_finding", "update_finding", "delete_finding", "flag_finding", "edit_checklist"])
    type = StringField(choices=["Created", "Updated", "Deleted", "Permission", "Config", "Run", "AI", "Compliance", "BulkRun", "Update"])
    department = StringField()
    people_impact = ListField(StringField())
    ai_context = StringField()
    changes = DictField()  # For updates, stores the changed fields and their new values
    previous_state = DictField()  # For updates and deletes, stores the previous state
    new_state = DictField()
    description = StringField()  # New field for detailed description
    
    def save(self, *args, **kwargs):
        # Ensure timestamp is in UTC
        if self.timestamp and self.timestamp.tzinfo is None:
            self.timestamp = self.timestamp.replace(tzinfo=timezone.utc)
        return super().save(*args, **kwargs)


class User(Document):
    email = EmailField(required=True, unique=True)
    password = BinaryField()
    name = StringField(required=True)
    role = StringField(required=True, choices=["workflow_admin", "platform_admin", "business_user", "data_manager"])
    department = StringField()  # New field for business_user


class MCPTool(Document):
    """Model Context Protocol tool registry entry.
    Used by AISettings.mcp_tools as a reference list.
    """
    name = StringField(required=True, unique=True)
    description = StringField()
    input_schema = DictField()
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

    def save(self, *args, **kwargs):
        self.updated_at = datetime.now()
        return super().save(*args, **kwargs)


class AISettings(Document):
    depth = IntField(required=True, default=5)
    # Name of MCP Server this setting should use (matches Server.name)
    mcp_server = StringField()
    server_name = StringField()
    server_summary = StringField()
    server_documentation = URLField()
    server_status = StringField(choices=['active', 'inactive', 'maintenance'], default='active')
    mcp_tools = ListField(ReferenceField('MCPTool'))
    search_strategies = ListField(StringField(choices=[
        'Breadth-first Search',
        'Depth-first Search',
        'A* Search',
        'Parallel Search',
        'Cot Search',
        'Web Search',
        'Vector Search',
        'Needle Search',
        'HyDE Search'
    ]))
    search_cost_per_100 = DictField()
    search_time_per_100 = DictField()
    trace_logging_bucket_s3_access_key = StringField(default="")
    trace_logging_bucket_s3_secret_key = StringField(default="")
    trace_logging_bucket_s3_region = StringField(default="")
    trace_logging_bucket_s3_bucket = StringField(default="")
    train_on_feedback = BooleanField(default=False)
    good_examples_vector_db_collection = StringField(default="good_examples")
    bad_examples_vector_db_collection = StringField(default="bad_examples")
    trace_logging_vector_db_collection = StringField(default="trace_logs")
    
    # New fields for compliance checking
    model_id = StringField(default="us.anthropic.claude-sonnet-4-20250514-v1:0")
    temperature = FloatField(default=0.0, min_value=0.0, max_value=1.0)
    max_tokens = IntField(default=4000, min_value=1000, max_value=8000)
    
    # Anti-hallucination settings
    enforce_verbatim_quotes = BooleanField(default=True)
    require_evidence_validation = BooleanField(default=True)
    max_findings_per_checklist = IntField(default=3, min_value=1, max_value=10)
    
    # Compliance check behavior
    compliance_prompt_style = StringField(choices=['strict', 'balanced', 'flexible'], default='strict')
    highlight_text_min_length = IntField(default=15)
    highlight_text_max_length = IntField(default=100)
    
    # Additional validation settings
    validate_dates_times = BooleanField(default=True)
    validate_quoted_text = BooleanField(default=True)
    fallback_on_validation_failure = BooleanField(default=True)
    
    # System prompts
    custom_system_prompt = StringField(default="")
    anti_hallucination_reminder = StringField(default="NEVER invent dates, times, or details. If information is not found, say 'not found'.")


class EntityFile(EmbeddedDocument):
    file_patterns = ListField(StringField())
    file_modality_id = StringField()
    file_system_prompt = StringField()


class EntityProperties(EmbeddedDocument):
    property_name = StringField()
    data_type = StringField()
    population_method = StringField()
    population_ai_command = StringField()

    
class EntitySamplingStrategy(EmbeddedDocument):
    property_name = StringField()
    sampling_strategy = StringField(choices=["Grouped", "Uniform", "Time-based", "Exhaustive"])
    strategy_json = StringField()
    
    
class ChecklistItems(Document):
    checklist_name = StringField(required=True)
    checklist_category = StringField()
    checklist_ai_description = StringField()
    assigned_to = ReferenceField('User')
    scheduled_runs = StringField()
    
    def save(self, *args, **kwargs):
        """Override save to create audit log with pipeline information"""
        is_new = self.id is None
        user_email = kwargs.pop('user_email', None)
        pipeline_id = kwargs.pop('pipeline_id', None)
        done_by = kwargs.pop('done_by', None)
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = ChecklistItems.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(ChecklistItems, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        description = None
        if not is_new and previous_state:
            for field, value in current_state.items():
                if field in previous_state and previous_state[field] != value:
                    changes[field] = value
            
            if changes:
                descriptions = []
                for field_name, new_value in changes.items():
                    old_value = previous_state.get(field_name)
                    descriptions.append(f"{field_name} changed from '{old_value}' to '{new_value}' for {self.checklist_name}")
                description = "; ".join(descriptions)
        else:
            # Description for new item
            description = f"{self.checklist_name} added"
        
        # Print debugging info to see what's happening
        from utils.audit import create_audit_log
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"Creating audit log for {self.checklist_name} with pipeline_id {pipeline_id}")
        
        # Create the audit log with pipeline_id and done_by
        create_audit_log(
            user_email=user_email,
            collection_name="ChecklistItems",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state,
            description=description,
            pipeline_id=pipeline_id,
            done_by=done_by
        )
        
        return result
    
    def delete(self, *args, **kwargs):
        """Override delete to create audit log with pipeline information"""
        # Extract user email and context
        user_email = kwargs.pop('user_email', None)
        pipeline_id = kwargs.pop('pipeline_id', None)
        done_by = kwargs.pop('done_by', None)
        
        # If pipeline_id is not provided, try to find it
        if not pipeline_id:
            # Check if this checklist is associated with any pipeline
            from models.models import Pipeline
            pipeline = Pipeline.objects(checklist_items=self).first()
            if pipeline:
                pipeline_id = str(pipeline.id)
        
        # Store the document state before deletion
        previous_state = self.to_mongo().to_dict()
        
        # Create description
        description = f"{self.checklist_name} deleted"
        
        # Call the parent class delete method
        result = super(ChecklistItems, self).delete(*args, **kwargs)
        
        # Create audit log with pipeline_id
        AuditLog(
            user_email=user_email,
            collection_name="ChecklistItems",
            document_id=str(self.id),
            action="delete",
            type="Deleted",
            previous_state=previous_state,
            new_state={},
            description=description,
            pipeline_id=pipeline_id,
            done_by=done_by
        ).save()
        
        return result

# New model for file-to-checklist mappings
class ChecklistFileMapping(Document):
    """
    Stores custom file mappings for checklists.
    Allows users to specify which files should be used for specific checklists.
    """
    pipeline = ReferenceField('Pipeline', required=True)
    checklist = ReferenceField('ChecklistItems', required=True)
    entity = ReferenceField('Entity', required=True)
    
    # List of file paths that should be used for this checklist-entity combination
    # These are the keys from entity_files_path
    selected_file_paths = ListField(StringField(), required=True)
    
    # Whether to use only these files (true) or merge with auto-selected files (false)
    exclusive = BooleanField(default=True)
    
    # Metadata
    created_by = EmailField(required=True)
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    
    # Optional description for why these files were selected
    description = StringField()
    
    meta = {
        'indexes': [
            ('pipeline', 'checklist', 'entity'),  # Unique combination
            'checklist',
            'entity',
            'pipeline'
        ]
    }
    
    def save(self, *args, **kwargs):
        """Override save to update timestamps and create audit log"""
        self.updated_at = datetime.now()
        
        is_new = self.id is None
        user_email = kwargs.pop('user_email', None) or self.created_by
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = ChecklistFileMapping.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(ChecklistFileMapping, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Create description
        checklist_name = self.checklist.checklist_name if self.checklist else "Unknown"
        entity_name = self.entity.entity_name if self.entity else "Unknown"
        
        if is_new:
            description = f"File mapping created for checklist '{checklist_name}' and entity '{entity_name}' with {len(self.selected_file_paths)} files"
        else:
            description = f"File mapping updated for checklist '{checklist_name}' and entity '{entity_name}'"
        
        # Create the audit log
        from utils.audit import create_audit_log
        create_audit_log(
            user_email=user_email,
            collection_name="ChecklistFileMapping",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes={} if is_new else {k: v for k, v in current_state.items() if k in previous_state and previous_state[k] != v},
            previous_state=previous_state,
            new_state=current_state,
            description=description,
            pipeline_id=str(self.pipeline.id) if self.pipeline else None
        )
        
        return result
    
    def delete(self, *args, **kwargs):
        """Override delete to create audit log"""
        user_email = kwargs.pop('user_email', None) or self.created_by
        
        # Store the document state before deletion
        previous_state = self.to_mongo().to_dict()
        
        # Create description
        checklist_name = self.checklist.checklist_name if self.checklist else "Unknown"
        entity_name = self.entity.entity_name if self.entity else "Unknown"
        description = f"File mapping deleted for checklist '{checklist_name}' and entity '{entity_name}'"
        
        # Call the parent class delete method
        result = super(ChecklistFileMapping, self).delete(*args, **kwargs)
        
        # Create audit log
        from utils.audit import create_audit_log
        create_audit_log(
            user_email=user_email,
            collection_name="ChecklistFileMapping",
            document_id=str(self.id),
            action="delete",
            previous_state=previous_state,
            new_state={},
            description=description,
            pipeline_id=str(self.pipeline.id) if self.pipeline else None
        )
        
        return result

class NotificationRules(EmbeddedDocument):
    rule_id = StringField(default=lambda: str(ObjectId()))  # Generate a default ID, not required
    rule_name = StringField()
    rule_recipient_emails = ListField(StringField())
    notification_frequency = StringField(choices=["Immediate", "Daily", "Weekly", "Monthly", "Quarterly", "Yearly", "On-Change"])
    message_template = StringField()
    notification_channel = StringField(choices=["Email", "Slack", "SMS", "In-app"])

class ReportingRules(EmbeddedDocument):
    rule_id = StringField(default=lambda: str(ObjectId()))  # Generate a default ID, not required
    template_name = StringField()
    reporting_frequency = StringField(choices=["Daily", "Weekly", "Monthly", "Quarterly", "Yearly"])
    report_recipient_emails = ListField(StringField())
    report_excel_fieldnames = DynamicField()  # Change to DynamicField to accept both string and list


class EntityConfig(Document):   
    entity_name = StringField(required=True)
    entity_description = StringField()
    entity_polling_frequency_in_seconds = IntField()
    data_source = StringField(choices=["S3", "Azure_Blob", "GCS", "Local Disk"])
    status = StringField(choices=["active", "inactive", "pending", "error"], default="active")
    
    # For S3 Inputs
    trace_logging_bucket_s3_access_key = StringField(default="")
    trace_logging_bucket_s3_secret_key = StringField(default="")
    trace_logging_bucket_s3_region = StringField(default="")
    trace_logging_bucket_s3_bucket = StringField(default="")
    trace_logging_bucket_s3_prefix = StringField(default="")
    
    # For Blob Storage
    trace_logging_blob_storage_connection_string = StringField(default="")
    trace_logging_blob_storage_container_name = StringField(default="")
    trace_logging_blob_storage_blob_prefix = StringField(default="")
    
    # For Google Cloud Storage
    trace_logging_gcs_bucket_name = StringField(default="")
    trace_logging_gcs_blob_prefix = StringField(default="")
    trace_logging_gcs_credentials_json = StringField(default="")
    trace_logging_gcs_project_id = StringField(default="")
    
    # for local file system
    absolute_path = StringField(default="")
    
    
    
    entity_files = EmbeddedDocumentListField(EntityFile)
    entity_properties = EmbeddedDocumentListField(EntityProperties)
    entity_sampling_strategy = EmbeddedDocumentListField(EntitySamplingStrategy)


class CrossCheckSource(Document):
    purpose = StringField()
    search_strategies = ListField(StringField(choices=["Cot Search", "Web Search", "Vector Search", "Needle Search", "HyDE Search"]))
    source_mcp_server = StringField()


class ReportTemplate(EmbeddedDocument):
    """Embedded document for storing report template information in pipelines"""
    template_id = StringField(required=True)  # Reference to DocumentTemplate ID
    template_name = StringField(required=True)
    template_description = StringField()
    yaml_s3_location = StringField(required=True)  # S3 path to YAML file
    pdf_s3_location = StringField()  # S3 path to generated PDF (optional)
    original_file_location = StringField()  # S3 path to original uploaded file
    template_version = StringField(default="1.0")
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    created_by = EmailField()
    usage_count = IntField(default=0)
    status = StringField(choices=["active", "inactive", "archived"], default="active")
    tags = ListField(StringField())
    category = StringField()

class Pipeline(Document):
    pipeline_name = StringField(required=True)
    pipeline_description = StringField()
    pipeline_status_paused = BooleanField(default=False)
    created_by = EmailField()
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    checklist_cron = StringField()
    max_retries = IntField()
    retry_delay_in_seconds = IntField()
    users = ListField(ReferenceField('User'))
    ai_settings = ReferenceField('AISettings')
    entity_config = ListField(ReferenceField('EntityConfig'))
    checklist_items = ListField(ReferenceField('ChecklistItems'))
    reporting_rules = ListField(EmbeddedDocumentField('ReportingRules'))
    cross_check_sources = ListField(ReferenceField('CrossCheckSource'))
    notification_rules = ListField(EmbeddedDocumentField('NotificationRules'))
    
    # Add Reports field for template tracking
    reports = ListField(EmbeddedDocumentField(ReportTemplate), default=list)
    
    # Add new fields
    last_run = DateTimeField()
    next_run = DateTimeField()
    frequency = StringField()  # Can be derived from checklist_cron if needed
    compliance_rate = FloatField(min_value=0.0, max_value=1.0)
    queue_items = IntField(default=0)
    alerts_7d = IntField(default=0)
    reports_7d = IntField(default=0)
    
    def add_report_template(self, template_id: str, template_name: str, yaml_location: str, 
                           created_by: str, description: str = None, pdf_location: str = None,
                           original_location: str = None, category: str = None, tags: List[str] = None):
        """Add a new report template to this pipeline"""
        report_template = ReportTemplate(
            template_id=template_id,
            template_name=template_name,
            template_description=description,
            yaml_s3_location=yaml_location,
            pdf_s3_location=pdf_location,
            original_file_location=original_location,
            created_by=created_by,
            category=category,
            tags=tags or []
        )
        
        if not self.reports:
            self.reports = []
        self.reports.append(report_template)
        return report_template
    
    def update_report_template(self, template_id: str, **kwargs):
        """Update an existing report template in this pipeline"""
        if self.reports:
            for report in self.reports:
                if report.template_id == template_id:
                    for key, value in kwargs.items():
                        if hasattr(report, key):
                            setattr(report, key, value)
                    report.updated_at = datetime.now()
                    return report
        return None
    
    def remove_report_template(self, template_id: str):
        """Remove a report template from this pipeline"""
        if self.reports:
            self.reports = [r for r in self.reports if r.template_id != template_id]
            return True
        return False
    
    def get_report_template(self, template_id: str):
        """Get a specific report template"""
        if self.reports:
            for report in self.reports:
                if report.template_id == template_id:
                    return report
        return None

class Entity(Document):
    entity_name = StringField(required=True)
    pipeline = ReferenceField(Pipeline, required=True)
    entity_type = ReferenceField(EntityConfig, required=True)
    entity_files_path = DictField(default={})  # Add default empty dict
    entity_metadata = DictField(default={})     # Add default empty dict
    
    # Logo fields
    logo_path = StringField()  # Path to the stored logo file
    logo_metadata = DictField(default={})  # Logo metadata (name, size, type, etc.)
    
    # Reports storage - similar to entity_files_path structure
    entity_reports = DictField(default={})  # Store reports with metadata
    
    # Add these fields
    processing_status = StringField(choices=[
        'pending', 'processing', 'completed', 'failed'
    ], default='pending')
    processing_message = StringField()
    processing_started_at = DateTimeField()
    processing_completed_at = DateTimeField()
    processing_attempts = IntField(default=0)
    
    def get_normalized_files_path(self):
        """
        Get a normalized version of entity_files_path
        Handle both old (dict with string values) and new (dict with object values) formats
        """
        normalized_files = {}
        try:
            if not self.entity_files_path:
                return {}
                
            # Handle the case when it's already in the desired format
            if all(isinstance(v, dict) for v in self.entity_files_path.values()):
                return self.entity_files_path
            
            # Handle string-based entity_files_path (old format)
            for file_path, value in self.entity_files_path.items():
                if isinstance(value, str):
                    # Old format - convert to new format
                    normalized_files[file_path] = {
                        "file_path": file_path,
                        "file_type": "unknown",
                        "file_size": 0,
                        "last_modified": datetime.now().isoformat()
                    }
                elif isinstance(value, dict):
                    # Already in the desired format
                    normalized_files[file_path] = value
            
            return normalized_files
            
        except Exception as e:
            # If anything goes wrong, return an empty dict and log the error
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Error normalizing entity_files_path: {str(e)}")
            return {}
            
    def add_file(self, file_path, file_type="unknown", file_size=0, last_modified=None, **extra_fields):
        """
        Add a file to the entity_files_path with proper structure
        Preserves any additional fields like credentials
        """
        if last_modified is None:
            last_modified = datetime.now().isoformat()
            
        if not self.entity_files_path:
            self.entity_files_path = {}
            
        self.entity_files_path[file_path] = {
            "file_path": file_path,
            "file_type": file_type,
            "file_size": file_size,
            "last_modified": last_modified
        }
        
        # Preserve any additional fields like credentials
        for key, value in extra_fields.items():
            self.entity_files_path[file_path][key] = value
            
        return self
    
    def save(self, *args, **kwargs):
        is_new = self.id is None
        user_email = kwargs.pop('user_email', None)
        skip_audit_log = kwargs.pop('skip_audit_log', False)
        is_user_action = kwargs.pop('is_user_action', False)  # Only log if explicitly marked as user action
        
        # Get pipeline ID for audit logging  
        pipeline_id = str(self.pipeline.id) if self.pipeline else None
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = Entity.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(Entity, self).save(*args, **kwargs)
        
        # Skip audit log if requested or if it's not a user action
        if skip_audit_log or not is_user_action:
            return result
        
        # Create audit log only for user actions
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        if not is_new:
            for key, value in current_state.items():
                if key in previous_state and previous_state[key] != value:
                    changes[key] = value
        
        # Create description
        if is_new:
            description = f"Entity '{self.entity_name}' created"
        else:
            changed_fields = list(changes.keys())
            if changed_fields:
                description = f"Entity '{self.entity_name}' updated: {', '.join(changed_fields)}"
            else:
                description = f"Entity '{self.entity_name}' updated"
        
        AuditLog(
            collection_name="Entity",
            document_id=str(self.id),
            action="create" if is_new else "update",
            user_email=user_email,
            pipeline_id=pipeline_id,
            type="Created" if is_new else "Updated",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state,
            description=description
        ).save()
        
        # Do NOT log processing status changes automatically - only when user-initiated
        
        return result
    
    def delete(self, *args, **kwargs):
        user_email = kwargs.pop('user_email', None)
        # Get the current state before deletion
        previous_state = self.to_mongo().to_dict()
        
        # Delete the document
        result = super(Entity, self).delete(*args, **kwargs)
        
        # Create audit log
        description = f"Entity {self.entity_name} deleted"
        
        # Get pipeline_id for audit context
        pipeline_id = None
        if self.pipeline:
            try:
                pipeline_id = str(self.pipeline.id)
            except Exception:
                pass
        
        AuditLog(
            collection_name="Entity",
            document_id=str(self.id),
            action="delete",
            user_email=user_email,
            pipeline_id=pipeline_id,
            type="Deleted",
            previous_state=previous_state,
            new_state={},
            description=description
        ).save()
        
        return result

class Sources(EmbeddedDocument):
    source_url = StringField()
    source_type = StringField(choices=["Web", "PDF", "Image", "Video", "Audio"])
    source_content = StringField()
    source_metadata = StringField()
    source_confidence_score = FloatField()
    
    # PDF specific fields
    page_number = IntField()
    highlight_text = StringField()
    
    # Image specific fields
    bounding_box_x = IntField()
    bounding_box_y = IntField() 
    bounding_box_width = IntField()
    bounding_box_height = IntField()
    box_color = StringField()
    box_line_width = IntField()
    
    # Video/Audio specific fields
    timestamp_start = FloatField()  # In seconds
    timestamp_end = FloatField()    # In seconds
    
    # Web specific fields
    xpath = StringField()
    css_selector = StringField()


class Findings(EmbeddedDocument):
    # A concise 1-2 sentence explanation of why this finding is considered compliant/non-compliant
    finding_summary = StringField()
    finding_name = StringField()
    finding_description = StringField()
    finding_severity = StringField(choices=["Low", "Medium", "High", "Critical"])
    finding_source_urls = EmbeddedDocumentListField(Sources)
    finding_evidence = StringField()  # Add evidence field to explain why the finding is considered compliant/non-compliant
    flagged_for_review = BooleanField(default=False)  # Add flag for review
    wcag_code_evidence = DictField()  # WCAG code blocks: current_code, suggested_code, diff_highlighted, explanation



class ChecklistReference(Document):
    """Reference materials for checklist runs (PDFs, URLs, Excel files, etc.)"""
    reference_name = StringField(required=True, max_length=200)
    reference_description = StringField(max_length=1000)
    reference_type = StringField(
        choices=["pdf", "url", "excel", "csv", "word", "text", "image"],
        required=True
    )
    
    # Reference content/location
    reference_url = URLField()  # For web URLs
    reference_file_path = StringField()  # For uploaded files
    s3_bucket = StringField()  # S3 storage bucket
    s3_key = StringField()  # S3 object key
    
    # Processing metadata
    last_processed = DateTimeField()
    processed_content = StringField()  # Extracted text content
    processing_status = StringField(
        choices=["pending", "processing", "completed", "failed"],
        default="pending"
    )
    processing_error = StringField()  # Error message if processing failed
    
    # Access and permissions
    created_by = EmailField(required=True)
    pipeline_id = StringField()  # Optional: restrict to specific pipeline
    is_public = BooleanField(default=False)  # Can be used across pipelines
    
    # File metadata
    file_size = IntField()  # Size in bytes
    file_format = StringField()  # Specific format (e.g., "pdf", "xlsx", "docx")
    mime_type = StringField()
    
    # Storage prefix mapping (similar to AWS S3 config example)
    storage_prefix = StringField()  # Custom prefix for file organization
    
    # Audit fields
    created_at = DateTimeField(default=lambda: datetime.now(timezone.utc))
    updated_at = DateTimeField(default=lambda: datetime.now(timezone.utc))
    
    def save(self, *args, **kwargs):
        self.updated_at = datetime.now(timezone.utc)
        return super().save(*args, **kwargs)
    
    meta = {
        'indexes': [
            'reference_type',
            'created_by',
            'pipeline_id',
            'processing_status',
            'created_at'
        ]
    }


class ChecklistRun(Document):
    checklist = ListField(ReferenceField('ChecklistItems'))
    entity = ListField(ReferenceField('Entity'))
    run_status = StringField(choices=["Pending", "Running", "Completed", "Failed"], default="Pending")
    run_type = StringField(choices=["Manual", "Scheduled"], default="Manual")
    run_priority = StringField(choices=["Low", "Medium", "High"], default="Medium")
    run_started_by = StringField(default="system")
    run_start_time = DateTimeField(default=datetime.now)
    run_end_time = DateTimeField()
    run_flagged_non_compliant = BooleanField(default=False)
    run_findings = ListField(EmbeddedDocumentField('Findings'))
    run_actionables = ListField(StringField(), default=list)  # New field: overall action items for this run
    run_message = StringField()
    applicability = StringField(choices=["Y", "NA"], default="Y")
    
    # Reference support
    references = ListField(ReferenceField('ChecklistReference'), default=list)  # References used in this run
    reference_summary = StringField()  # Summary of how references were used
    
    # Authentication support for URL processing
    authentication_cookies = DictField()  # Store cookies for authenticated URL access
    authentication_headers = DictField()  # Store additional headers for authenticated requests
    
    def save(self, *args, **kwargs):
        is_new = self.id is None
        user_email = kwargs.pop('user_email', None)
        department = kwargs.pop('department', None)
        done_by = kwargs.pop('done_by', None)
        skip_audit_log = kwargs.pop('skip_audit_log', False)
        initiated_by = kwargs.pop('initiated_by', None)
        is_user_action = kwargs.pop('is_user_action', False)  # Only log if explicitly marked as user action
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = ChecklistRun.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(ChecklistRun, self).save(*args, **kwargs)
        
        # Skip audit log if requested or if it's not a user action
        if skip_audit_log or not is_user_action:
            return result
        
        # Get checklist and entity names for audit logging
        checklist_names = []
        for c in self.checklist:
            if hasattr(c, 'checklist_name'):
                checklist_names.append(c.checklist_name)
        
        entity_names = []
        for e in self.entity:
            if hasattr(e, 'entity_name'):
                entity_names.append(e.entity_name)
        
        # Get pipeline ID for audit log
        pipeline_id = None
        for entity in self.entity:
            if hasattr(entity, 'pipeline') and entity.pipeline:
                pipeline_id = str(entity.pipeline.id)
                break
        
        # Use dedicated audit logging functions for better tracking
        if is_new:
            # Log creation with proper user context
            from utils.audit import log_checklist_run_creation
            run_type = getattr(self, 'run_type', 'Manual')
            # Get current user from signals if user_email not provided
            if not user_email:
                from models.signals import get_current_user
                user_email = get_current_user()
            log_checklist_run_creation(
                user_email=user_email,
                run_id=str(self.id),
                checklist_names=checklist_names,
                entity_names=entity_names,
                pipeline_id=pipeline_id,
                run_type=run_type,
                initiated_by=initiated_by
            )
        else:
            # Check for status changes and log them appropriately - ONLY for user actions
            current_state = self.to_mongo().to_dict()
            if 'run_status' in current_state and 'run_status' in previous_state:
                old_status = previous_state.get('run_status')
                new_status = current_state.get('run_status')
                if old_status != new_status:
                    from utils.audit import log_checklist_run_status_change
                    # Get current user from signals if user_email not provided
                    if not user_email:
                        from models.signals import get_current_user
                        user_email = get_current_user()
                    log_checklist_run_status_change(
                        user_email=user_email,
                        run_id=str(self.id),
                        checklist_names=checklist_names,
                        entity_names=entity_names,
                        pipeline_id=pipeline_id,
                        previous_status=old_status,
                        new_status=new_status,
                        initiated_by=initiated_by
                    )
        
        return result
    
    def delete(self, *args, **kwargs):
        user_email = kwargs.pop('user_email', None)
        # Get the current state before deletion
        previous_state = self.to_mongo().to_dict()
        
        # Get checklist and entity names for better descriptions
        checklist_names = []
        for c in self.checklist:
            if hasattr(c, 'checklist_name'):
                checklist_names.append(c.checklist_name)
        
        entity_names = []
        for e in self.entity:
            if hasattr(e, 'entity_name'):
                entity_names.append(e.entity_name)
        
        checklist_str = ", ".join(checklist_names) if checklist_names else "Unknown checklist"
        entities_str = ", ".join(entity_names) if entity_names else "Unknown entities"
        
        # Delete the document
        result = super(ChecklistRun, self).delete(*args, **kwargs)
        
        # Create audit log
        description = f"{checklist_str} run deleted for {entities_str}"
        
        AuditLog(
            collection_name="ChecklistRun",
            document_id=str(self.id),
            action="delete",
            user_email=user_email,
            previous_state=previous_state,
            new_state={},
            description=description
        ).save()
        
        return result


class PipelineEntityProcessingCosts(Document):
    pipeline = ReferenceField('Pipeline')
    created_at_date = DateTimeField(default=datetime.now)
    entity = ReferenceField('Entity')
    total_files = IntField()
    modalities_used = ListField(StringField())
    total_cost = FloatField()
    total_processing_time = IntField()

class ChecklistRunCosts(Document):
    pipeline = ReferenceField('Pipeline')
    created_at_date = DateTimeField(default=datetime.now)
    checklist_run = ReferenceField('ChecklistRun')
    total_cost = FloatField()
    total_processing_time = IntField()
    
class NotificationsSent(Document):
    pipeline = ReferenceField('Pipeline')
    created_at_date = DateTimeField(default=datetime.now)
    notification_sent_to = ListField(StringField())
    notification_text = StringField()
    notification_sent_status = StringField(choices=["Pending", "Sent", "Failed"])
    sent_via = StringField(choices=["Email", "Slack", "SMS", "In-app"])
    metadata = DictField(default={})
    
    def save(self, *args, **kwargs):
        is_new = self.id is None
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = NotificationsSent.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(NotificationsSent, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        if not is_new:
            for key, value in current_state.items():
                if key in previous_state and previous_state[key] != value:
                    changes[key] = value
        
        AuditLog(
            collection_name="NotificationsSent",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state
        ).save()
        
        return result
    
    def delete(self, *args, **kwargs):
        # Get the current state before deletion
        previous_state = self.to_mongo().to_dict()
        
        # Delete the document
        result = super(NotificationsSent, self).delete(*args, **kwargs)
        
        # Create audit log
        AuditLog(
            collection_name="NotificationsSent",
            document_id=str(self.id),
            action="delete",
            previous_state=previous_state,
            new_state={}
        ).save()
        
        return result

class ReportGeneration(Document):
    pipeline = ReferenceField('Pipeline')
    created_at_date = DateTimeField(default=datetime.now)
    report_name = StringField()
    report_url = URLField()
    
    def save(self, *args, **kwargs):
        is_new = self.id is None
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = ReportGeneration.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(ReportGeneration, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        if not is_new:
            for key, value in current_state.items():
                if key in previous_state and previous_state[key] != value:
                    changes[key] = value
        
        AuditLog(
            collection_name="ReportGeneration",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state
        ).save()
        
        return result
    
    def delete(self, *args, **kwargs):
        # Get the current state before deletion
        previous_state = self.to_mongo().to_dict()
        
        # Delete the document
        result = super(ReportGeneration, self).delete(*args, **kwargs)
        
        # Create audit log
        AuditLog(
            collection_name="ReportGeneration",
            document_id=str(self.id),
            action="delete",
            previous_state=previous_state,
            new_state={}
        ).save()
        
        return result

class Server(Document):
    name = StringField(required=True)
    summary = StringField(required=True)
    documentation = StringField(required=True)  # Changed from URLField to StringField
    server_url = StringField(required=True)
    status = StringField(choices=["active", "maintenance", "offline"], default="active")
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)

class SentFindingNotification(Document):
    pipeline = ReferenceField('Pipeline')
    rule_id = StringField(required=True)
    finding_id = StringField(required=True)  # The ID of the finding that was sent
    checklist_run_id = StringField(required=True)  # The checklist run ID that contained the finding
    entity_id = StringField()  # The entity ID related to the finding
    sent_date = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            {'fields': ['pipeline', 'rule_id', 'finding_id']},
            {'fields': ['sent_date']}
        ]
    }
    
    def save(self, *args, **kwargs):
        is_new = self.id is None
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = SentFindingNotification.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(SentFindingNotification, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        if not is_new:
            for key, value in current_state.items():
                if key in previous_state and previous_state[key] != value:
                    changes[key] = value
        
        AuditLog(
            collection_name="SentFindingNotification",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state
        ).save()
        
        return result

class NotificationUser(Document):
    """
    Users who will receive notifications for specific pipelines
    with customized notification preferences.
    """
    user_email = StringField(required=True)
    user_name = StringField()
    pipeline = ReferenceField('Pipeline', required=True)
    notification_frequency = StringField(choices=["Immediate", "Daily", "Weekly", "Monthly", "Quarterly", "Yearly", "On-Change"], default="Daily")
    notification_channel = StringField(choices=["Email", "Slack", "SMS", "In-app"], default="Email")
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    last_notified_at = DateTimeField()
    is_active = BooleanField(default=True)
    
    meta = {
        'indexes': [
            {'fields': ['user_email', 'pipeline']},
            {'fields': ['notification_frequency']},
            {'fields': ['updated_at']}
        ],
        'collection': 'notification_users'
    }
    
    def save(self, *args, **kwargs):
        is_new = self.id is None
        self.updated_at = datetime.now()
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = NotificationUser.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(NotificationUser, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        if not is_new:
            for key, value in current_state.items():
                if key in previous_state and previous_state[key] != value:
                    changes[key] = value
        
        AuditLog(
            collection_name="NotificationUser",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state
        ).save()
        
        return result

class FindingsVersions(Document):
    """
    Tracks versions of checklist runs for entities with comprehensive diff tracking.
    Each version represents a snapshot of findings for an entity at a specific point in time.
    """
    entity = ReferenceField('Entity', required=True)
    version_number = StringField(required=True)  # e.g., "1.0", "2.0", "2.1"
    version_date = DateTimeField(default=datetime.now)
    
    # Summary generated by LLM
    version_summary = StringField()  # AI-generated summary of changes
    
    # Checklist run details included in this version
    checklist_runs = ListField(ReferenceField('ChecklistRun'))
    
    # File changes tracking
    file_changes = ListField(DictField())  # [{"file_path": "...", "change_type": "added/modified/deleted", "description": "..."}]
    
    # Compliance cases tracking
    compliance_cases = ListField(DictField())  # [{"case_name": "...", "change_type": "added/modified/removed", "category": "...", "description": "..."}]
    
    # Prompt improvements tracking
    prompt_improvements = ListField(StringField())
    
    # Output improvements tracking
    output_improvements = ListField(StringField())
    
    # Comparison with previous version
    previous_version = ReferenceField('FindingsVersions')
    
    # Overall compliance status for this version
    overall_compliance_status = StringField(choices=["COMPLIANT", "PARTIALLY_COMPLIANT", "NON_COMPLIANT"], default="PARTIALLY_COMPLIANT")
    
    # Key metrics
    total_findings = IntField(default=0)
    non_compliant_findings = IntField(default=0)
    files_analyzed = IntField(default=0)
    
    # Metadata
    created_by = StringField(default="system")
    created_at = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            ('entity', 'version_number'),  # Unique combination
            'entity',
            'version_date',
            'overall_compliance_status'
        ]
    }
    
    def save(self, *args, **kwargs):
        """Override save to create audit log"""
        is_new = self.id is None
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = FindingsVersions.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(FindingsVersions, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        if not is_new:
            for key, value in current_state.items():
                if key in previous_state and previous_state[key] != value:
                    changes[key] = value
        
        AuditLog(
            collection_name="FindingsVersions",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state
        ).save()
        
        return result


# ===========================
# Document Template Generation Models
# ===========================

class TemplateField(EmbeddedDocument):
    """Represents a template variable/field that can be filled with dynamic content"""
    field_name = StringField(required=True)  # e.g., "document_title", "content_introduction"
    field_type = StringField(choices=["text", "image", "table", "list", "number", "date"], default="text")
    data_source = StringField()  # Where this field gets its data from
    description = StringField()  # Human-readable description of what this field represents
    default_value = StringField()  # Default value if no data is provided
    is_required = BooleanField(default=False)
    validation_rules = DictField()  # JSON validation rules for the field


class TemplateStyle(EmbeddedDocument):
    """Represents styling information extracted from the document"""
    element_type = StringField(choices=["heading", "paragraph", "table", "list", "image", "section"], required=True)
    font_family = StringField()
    font_size = StringField()
    font_weight = StringField()
    font_color = StringField()
    background_color = StringField()
    border_style = DictField()  # Border properties
    margin = DictField()  # Margin properties
    padding = DictField()  # Padding properties
    alignment = StringField(choices=["left", "center", "right", "justify"])
    line_height = StringField()
    custom_css = StringField()  # Additional CSS properties


class DocumentStructure(EmbeddedDocument):
    """Represents the hierarchical structure of the document"""
    element_type = StringField(choices=["section", "column", "paragraph", "heading", "table", "list", "image", "chart"], required=True)
    element_id = StringField()  # Unique identifier for this element
    parent_id = StringField()  # ID of parent element for hierarchy
    order = IntField(default=0)  # Order within the parent
    content = StringField()  # The actual content or template variable
    styles = EmbeddedDocumentField(TemplateStyle)
    attributes = DictField()  # Additional attributes (colspan, rowspan, etc.)
    children = ListField(StringField())  # List of child element IDs


class DocumentAnalysis(EmbeddedDocument):
    """Stores the AI analysis results of the document"""
    analysis_model = StringField(default="us.anthropic.claude-sonnet-4-20250514-v1:0")
    analysis_timestamp = DateTimeField(default=datetime.now)
    extracted_text = StringField()  # Full extracted text
    document_type = StringField()  # Type of document (report, invoice, letter, etc.)
    layout_description = StringField()  # AI description of the layout
    content_summary = StringField()  # Summary of the document content
    identified_sections = ListField(StringField())  # List of identified sections
    color_palette = ListField(StringField())  # Identified colors in the document
    confidence_score = FloatField(min_value=0.0, max_value=1.0)  # Analysis confidence
    processing_method = StringField(choices=["vision", "ocr", "text_extraction"], default="vision")
    errors = ListField(StringField())  # Any errors during analysis


class DocumentTemplate(Document):
    """Main model for storing generated document templates"""
    template_name = StringField(required=True)
    description = StringField()
    original_filename = StringField(required=True)
    file_type = StringField(choices=["pdf", "docx", "xlsx", "pptx", "image"], required=True)
    file_size = IntField()  # Size in bytes
    
    # Template generation metadata
    created_by = EmailField(required=True)
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    version = StringField(default="1.0")
    status = StringField(choices=["processing", "completed", "failed"], default="processing")
    
    # Pipeline-specific storage
    pipeline_id = StringField()  # Optional: Associates template with a pipeline
    pipeline_bucket = StringField()  # S3 bucket for pipeline-specific storage
    pipeline_prefix = StringField()  # S3 prefix for organizing files
    storage_type = StringField(choices=["local", "pipeline_s3", "general_s3"], default="local")
    
    # Analysis results
    analysis = EmbeddedDocumentField(DocumentAnalysis)
    
    # Template structure
    document_structure = ListField(EmbeddedDocumentField(DocumentStructure))
    template_fields = ListField(EmbeddedDocumentField(TemplateField))
    global_styles = ListField(EmbeddedDocumentField(TemplateStyle))
    
    # Generated outputs
    yaml_template = StringField()  # Generated YAML template
    json_config = StringField()  # Generated JSON configuration
    
    # File storage information
    original_file_path = StringField()  # Path to original uploaded file
    processed_file_path = StringField()  # Path to processed file (if any)
    
    # Pipeline-specific file paths in S3
    s3_yaml_path = StringField()  # S3 path for YAML template
    s3_pdf_path = StringField()  # S3 path for generated PDF
    s3_original_path = StringField()  # S3 path for original file
    
    # Usage statistics
    usage_count = IntField(default=0)
    last_used = DateTimeField()
    
    # Categorization
    category = StringField()  # Document category (financial, legal, etc.)
    tags = ListField(StringField())  # User-defined tags
    
    meta = {
        'indexes': [
            'template_name',
            'created_by',
            'file_type',
            'created_at',
            'category',
            'status'
        ],
        'collection': 'document_templates'
    }
    
    def save(self, *args, **kwargs):
        """Override save to create audit log and update timestamps"""
        is_new = self.id is None
        self.updated_at = datetime.now()
        
        # Extract user email from kwargs
        user_email = kwargs.pop('user_email', None) or self.created_by
        
        # Get previous state if it's an update
        previous_state = {}
        if not is_new:
            previous_doc = DocumentTemplate.objects(id=self.id).first()
            if previous_doc:
                previous_state = previous_doc.to_mongo().to_dict()
        
        # Save the document
        result = super(DocumentTemplate, self).save(*args, **kwargs)
        
        # Create audit log
        current_state = self.to_mongo().to_dict()
        
        # Determine changes if it's an update
        changes = {}
        description = None
        if not is_new and previous_state:
            for field, value in current_state.items():
                if field in previous_state and previous_state[field] != value:
                    changes[field] = value
            
            if changes:
                descriptions = []
                for field_name, new_value in changes.items():
                    old_value = previous_state.get(field_name)
                    descriptions.append(f"{field_name} changed from '{old_value}' to '{new_value}' for template {self.template_name}")
                description = "; ".join(descriptions)
        else:
            description = f"Document template '{self.template_name}' created from {self.original_filename}"
        
        # Create audit log
        from utils.audit import create_audit_log
        create_audit_log(
            user_email=user_email,
            collection_name="DocumentTemplate",
            document_id=str(self.id),
            action="create" if is_new else "update",
            changes=changes,
            previous_state=previous_state,
            new_state=current_state,
            description=description
        )
        
        return result
    
    def delete(self, *args, **kwargs):
        """Override delete to create audit log"""
        user_email = kwargs.pop('user_email', None)
        
        # Store the document state before deletion
        previous_state = self.to_mongo().to_dict()
        description = f"Document template '{self.template_name}' deleted"
        
        # Create audit log before deletion
        from utils.audit import create_audit_log
        create_audit_log(
            user_email=user_email,
            collection_name="DocumentTemplate",
            document_id=str(self.id),
            action="delete",
            previous_state=previous_state,
            description=description
        )
        
        # Call the parent class delete method
        return super(DocumentTemplate, self).delete(*args, **kwargs)
    
    def increment_usage(self):
        """Increment usage count and update last used timestamp"""
        self.usage_count += 1
        self.last_used = datetime.now()
        self.save()
    
    def get_template_variables(self):
        """Get all template variables as a dictionary"""
        variables = {}
        for field in self.template_fields:
            variables[field.field_name] = {
                "type": field.field_type,
                "description": field.description,
                "default_value": field.default_value,
                "is_required": field.is_required
            }
        return variables


class QuerySecurityConfig(Document):
    """Configuration for query security and permissions per pipeline"""
    pipeline = ReferenceField('Pipeline', required=True)
    allowed_tables = ListField(StringField(), default=[])  # Whitelist of queryable collections
    prohibited_keywords = ListField(StringField(), default=[
        'DROP', 'DELETE', 'UPDATE', 'INSERT', 'CREATE', 'ALTER', 
        'TRUNCATE', 'EXEC', 'EXECUTE', 'SCRIPT', 'SYSTEM'
    ])
    max_query_length = IntField(default=10000)
    allowed_operations = ListField(StringField(choices=[
        'find', 'aggregate', 'count', 'distinct', 'group', 'mongodb'
    ]), default=['find', 'aggregate', 'count', 'mongodb'])
    row_limit = IntField(default=10000)  # Maximum documents returnable
    timeout_ms = IntField(default=30000)  # Query execution timeout
    
    # Rate limiting
    queries_per_minute = IntField(default=60)
    queries_per_hour = IntField(default=1000)
    concurrent_queries = IntField(default=5)
    
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    created_by = EmailField()
    
    meta = {
        'indexes': [
            'pipeline',
            'created_at'
        ]
    }


class SavedView(Document):
    """Saved database views/queries for users"""
    name = StringField(required=True, max_length=200)
    description = StringField(max_length=1000)
    pipeline = ReferenceField('Pipeline', required=True)
    
    # Query definition
    query_type = StringField(choices=['mongodb', 'aggregation', 'text_search'], default='mongodb')
    query_definition = DictField(required=True)  # MongoDB query object
    aggregation_pipeline = ListField(DictField())  # For aggregation queries
    
    # Parameters for dynamic queries
    parameters = DictField(default={})
    parameter_schema = DictField(default={})  # JSON schema for parameters
    
    # Metadata
    owner = ReferenceField('User', required=True)
    is_public = BooleanField(default=False)
    is_template = BooleanField(default=False)
    tags = ListField(StringField(), default=[])
    category = StringField(max_length=100)
    
    # Usage statistics
    execution_count = IntField(default=0)
    last_executed = DateTimeField()
    average_execution_time = FloatField()  # in milliseconds
    
    # Sharing
    shared_with_users = ListField(ReferenceField('User'), default=[])
    shared_with_roles = ListField(StringField(), default=[])
    
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            'pipeline',
            'owner',
            'is_public',
            'category',
            'tags',
            'created_at'
        ]
    }


class QueryTemplate(Document):
    """Pre-built query templates for common use cases"""
    name = StringField(required=True, max_length=200)
    description = StringField(max_length=1000)
    category = StringField(required=True, max_length=100)
    
    # Target collections/tables
    applicable_collections = ListField(StringField(), required=True)
    
    # Query definition
    query_type = StringField(choices=['mongodb', 'aggregation', 'text_search'], default='mongodb')
    template_query = DictField(required=True)  # Template with placeholders
    aggregation_template = ListField(DictField())
    
    # Parameters
    parameters = ListField(DictField(), default=[])  # Parameter definitions
    # Example: [{"name": "days", "type": "number", "required": true, "default": 7}]
    
    # Usage examples and documentation
    example_usage = StringField()
    expected_output = StringField()
    use_case_description = StringField()
    
    # Metadata
    created_by = EmailField()
    is_active = BooleanField(default=True)
    difficulty_level = StringField(choices=['beginner', 'intermediate', 'advanced'], default='beginner')
    estimated_execution_time = FloatField()  # in milliseconds
    
    created_at = DateTimeField(default=datetime.now)
    updated_at = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            'category',
            'applicable_collections',
            'is_active',
            'difficulty_level'
        ]
    }


class QueryAuditLog(Document):
    """Audit log for all database queries executed through the system"""
    pipeline = ReferenceField('Pipeline', required=True)
    user = ReferenceField('User', required=True)
    
    # Query details
    query_type = StringField(choices=['mongodb', 'aggregation', 'text_search'], required=True)
    query_definition = DictField()  # The actual query executed
    collection_name = StringField()  # Target collection
    parameters = DictField(default={})
    
    # Execution details
    execution_time_ms = FloatField()
    rows_returned = IntField()
    bytes_returned = IntField()
    success = BooleanField(required=True)
    error_message = StringField()
    
    # Security context
    ip_address = StringField()
    user_agent = StringField()
    
    # Rate limiting status
    rate_limit_hit = BooleanField(default=False)
    concurrent_queries_count = IntField(default=1)
    
    timestamp = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            'pipeline',
            'user',
            'timestamp',
            'success',
            'collection_name',
            ('pipeline', 'timestamp'),  # Compound index for filtering
            ('user', 'timestamp')       # Compound index for user queries
        ]
    }


class QueryCache(Document):
    """Cache for query results to improve performance"""
    pipeline = ReferenceField('Pipeline', required=True)
    
    # Query identification
    query_hash = StringField(required=True, unique=True)  # SHA256 of query + params
    query_definition = DictField()
    parameters = DictField(default={})
    collection_name = StringField()
    
    # Cached results
    result_data = DictField()  # The actual cached results
    result_count = IntField()
    result_size_bytes = IntField()
    
    # Cache metadata
    created_at = DateTimeField(default=datetime.now)
    expires_at = DateTimeField(required=True)
    hit_count = IntField(default=0)
    last_accessed = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            'query_hash',
            'pipeline',
            'expires_at',
            'collection_name',
            'created_at'
        ]
    }


class QueryPerformanceMetrics(Document):
    """Performance metrics for query optimization"""
    pipeline = ReferenceField('Pipeline', required=True)
    collection_name = StringField()
    
    # Query pattern identification
    query_pattern_hash = StringField()  # Hash of query structure (without parameter values)
    query_pattern = DictField()  # Anonymized query pattern
    
    # Performance statistics
    execution_count = IntField(default=1)
    total_execution_time_ms = FloatField(default=0)
    average_execution_time_ms = FloatField(default=0)
    min_execution_time_ms = FloatField()
    max_execution_time_ms = FloatField()
    
    # Resource usage
    average_rows_returned = FloatField(default=0)
    max_rows_returned = IntField(default=0)
    average_bytes_returned = FloatField(default=0)
    
    # Optimization suggestions
    optimization_suggestions = ListField(StringField(), default=[])
    index_suggestions = ListField(DictField(), default=[])
    
    # Timestamps
    first_seen = DateTimeField(default=datetime.now)
    last_seen = DateTimeField(default=datetime.now)
    
    meta = {
        'indexes': [
            'pipeline',
            'collection_name',
            'query_pattern_hash',
            'average_execution_time_ms',
            'last_seen'
        ]
    }


class ReportQueue(Document):
    """Queue for report generation requests"""
    entity_id = StringField(required=True)
    pipeline_id = StringField()
    report_type = StringField(required=True, choices=["executive", "comprehensive", "technical", "litigation"])
    requested_by = EmailField()
    requested_at = DateTimeField(default=datetime.now)
    
    # Processing status
    status = StringField(choices=[
        'queued', 'processing', 'completed', 'failed'
    ], default='queued')
    
    # Processing details
    started_at = DateTimeField()
    completed_at = DateTimeField()
    processing_message = StringField()
    attempts = IntField(default=0)
    max_attempts = IntField(default=3)
    
    # Report details
    report_id = StringField()  # Generated when processing starts
    s3_key = StringField()     # S3 location when completed
    file_size = IntField()     # File size in bytes
    
    # Optional parameters
    date_range_start = DateTimeField()
    date_range_end = DateTimeField()
    
    meta = {
        'collection': 'report_queue',
        'indexes': [
            'entity_id',
            'status',
            'requested_at',
            'report_type'
        ]
    }