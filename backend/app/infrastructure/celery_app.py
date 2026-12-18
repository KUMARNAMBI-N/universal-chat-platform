"""Celery application configuration, queue routing, Beat schedules & reliability flags."""

from celery import Celery

from app.core.config import get_settings


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "ubp_worker",
        broker=settings.celery_broker_url,
        backend=settings.celery_result_backend,
        include=[
            "app.modules.notifications.tasks",
            "app.modules.hr.tasks",
            "app.modules.crm.tasks",
            "app.modules.clients.tasks",
            "app.modules.tenant_provisioning.tasks",
            "app.modules.catalogue.tasks",
        ],
    )
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        worker_cancel_long_running_tasks_on_connection_loss=True,
        worker_hijack_root_logger=False,
        broker_connection_retry_on_startup=True,
        task_soft_time_limit=120,
        task_time_limit=180,
        task_default_queue="default",
        task_routes={
            "app.modules.knowledge.*": {"queue": "ai_ingestion"},
            "app.modules.workflows.*": {"queue": "workflows"},
            "app.modules.websites.*": {"queue": "publishing"},
            "app.modules.notifications.*": {"queue": "notifications"},
            "app.modules.hr.*": {"queue": "hr"},
            "app.modules.crm.*": {"queue": "crm"},
            "app.modules.clients.*": {"queue": "clients"},
            "app.modules.tenant_provisioning.*": {"queue": "provisioning"},
            "app.modules.catalogue.*": {"queue": "catalogue"},
        },
        beat_schedule={
            "process-notification-outbox": {
                "task": "app.modules.notifications.tasks.process_outbox_batch",
                "schedule": 15.0,
                "options": {"queue": "notifications"},
            },
            "hr-activate-future-assignments": {
                "task": "app.modules.hr.tasks.activate_due_future_assignments",
                "schedule": 3600.0,
                "options": {"queue": "hr"},
            },
            "hr-check-expiries-and-reminders": {
                "task": "app.modules.hr.tasks.run_daily_hr_reminders",
                "schedule": 86400.0,
                "options": {"queue": "hr"},
            },
            "crm-process-sequence-steps": {
                "task": "app.modules.crm.tasks.run_crm_sequence_steps",
                "schedule": 300.0,
                "options": {"queue": "crm"},
            },
            "clients-onboarding-and-renewal-reminders": {
                "task": "app.modules.clients.tasks.run_onboarding_and_renewal_reminders",
                "schedule": 3600.0,
                "options": {"queue": "clients"},
            },
            "clients-health-and-dormancy-recalculation": {
                "task": "app.modules.clients.tasks.run_dormancy_and_health_recalculation",
                "schedule": 86400.0,
                "options": {"queue": "clients"},
            },
            "provisioning-domain-ssl-checks": {
                "task": "app.modules.tenant_provisioning.tasks.run_domain_and_ssl_checks",
                "schedule": 1800.0,
                "options": {"queue": "provisioning"},
            },
            "provisioning-deletion-and-quota-checks": {
                "task": "app.modules.tenant_provisioning.tasks.run_deletion_and_quota_checks",
                "schedule": 3600.0,
                "options": {"queue": "provisioning"},
            },
            "catalogue-scheduled-maintenance": {
                "task": "app.modules.catalogue.tasks.run_scheduled_catalogue_maintenance",
                "schedule": 3600.0,
                "options": {"queue": "catalogue"},
            },
            "catalogue-completeness-audit": {
                "task": "app.modules.catalogue.tasks.run_catalogue_completeness_audit",
                "schedule": 86400.0,
                "options": {"queue": "catalogue"},
            },
            "crm-score-decay-and-stalled-alerts": {
                "task": "app.modules.crm.tasks.run_crm_score_decay_and_stalled_alerts",
                "schedule": 86400.0,
                "options": {"queue": "crm"},
            },
        },
    )
    return app


celery_app = create_celery_app()
