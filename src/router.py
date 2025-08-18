import asyncio
from fastapi import APIRouter
from pydantic import BaseModel

from .services import process_task

router = APIRouter()

class TaskRequest(BaseModel):
    task_id: str
    endpoint: str
    webhook_callback_url: str
    dns_config: dict

@router.post("/add")
async def receive_task(task: TaskRequest):
    """Receive new task from API"""
    try:
        asyncio.create_task(process_task(task.task_id, task.endpoint, task.webhook_callback_url, task.dns_config))
        return {"status": "accepted"}
    except:
        Exception("Something went wrong")


