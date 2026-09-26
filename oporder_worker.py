import os
from pathlib import Path


from celery import Celery
from dotenv import load_dotenv

from app.single_command_pipeline import run_single_command_pipeline
from app.pipeline import run_pipeline_for_text


ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

celery_app = Celery(
    "opord_worker",
    broker=os.getenv("CELERY_BROKER_URL") or "redis://127.0.0.1:6379/0",
    backend=os.getenv("CELERY_RESULT_BACKEND") or "redis://127.0.0.1:6379/1",
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    result_expires=3600,
)


@celery_app.task(
    name="opord.convert_transcript",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def convert_transcript(self, transcript: str, mode: str):
    print(f"Received transcript for processing in mode '{mode}': {transcript[:50]}...")
    if mode == "dialogue":
        result = run_single_command_pipeline(
            command_text=transcript,
        )

    elif mode == "opord":
        print("Running oporder mode processing...")
        result = run_pipeline_for_text(transcript)

    else:
        raise ValueError(f"Unsupported mode: {mode}")

    return result