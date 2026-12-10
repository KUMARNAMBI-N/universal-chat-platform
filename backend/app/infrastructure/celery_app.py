from celery import Celery

from app.core.config import get_settings


def create_celery_app() -> Celery:
    settings = get_settings()
    app = Celery(
        "ubp_worker",
        broker=settings.celery_broker_url,
        backend=settings.celery_result_backend,
    )
    app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_track_started=True,
        task_default_queue="default",
        task_routes={
            "app.modules.knowledge.*": {"queue": "ai_ingestion"},
            "app.modules.workflows.*": {"queue": "workflows"},
            "app.modules.websites.*": {"queue": "publishing"},
            "app.modules.notifications.*": {"queue": "notifications"},
        },
    )
    return app


celery_app = create_celery_app()
