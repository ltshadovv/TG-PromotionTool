"""
Pure sending engine – no Streamlit dependency.
Supports: delay, random delay, pause, resume, stop, progress, retry.
"""

import asyncio
import random
import time
from typing import List, Dict, Optional, Callable
from dataclasses import dataclass, field
from enum import Enum

from database import add_history, add_log, get_all_recipients


class SendState(Enum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    FINISHED = "finished"


@dataclass
class SendJob:
    chat_id: int
    recipient_id: int
    name: str
    message: str
    media_path: Optional[str] = None


@dataclass
class SendResult:
    success: int = 0
    failed: int = 0
    skipped: int = 0
    errors: List[str] = field(default_factory=list)
    failed_jobs: List[SendJob] = field(default_factory=list)


class Sender:
    def __init__(self, client):
        """
        client: Telethon TelegramClient instance (already connected)
        """
        self.client = client
        self.state = SendState.IDLE
        self._pause_event = asyncio.Event()
        self._pause_event.set()  # not paused initially
        self._stop_flag = False
        self.current_index = 0
        self.total = 0
        self.current_name = ""
        self.result = SendResult()

    def pause(self):
        if self.state == SendState.RUNNING:
            self.state = SendState.PAUSED
            self._pause_event.clear()
            add_log("info", "Sending paused")

    def resume(self):
        if self.state == SendState.PAUSED:
            self.state = SendState.RUNNING
            self._pause_event.set()
            add_log("info", "Sending resumed")

    def stop(self):
        self._stop_flag = True
        self._pause_event.set()  # unblock if paused
        self.state = SendState.STOPPED
        add_log("info", "Stop requested")

    def reset(self):
        self.state = SendState.IDLE
        self._stop_flag = False
        self._pause_event.set()
        self.current_index = 0
        self.total = 0
        self.current_name = ""
        self.result = SendResult()

    async def send_one(self, job: SendJob) -> bool:
        """Send a single message. Returns True on success."""
        try:
            if job.media_path:
                await self.client.send_file(
                    job.chat_id,
                    job.media_path,
                    caption=job.message or None
                )
            else:
                await self.client.send_message(job.chat_id, job.message)
            return True
        except Exception as e:
            error_msg = str(e)
            add_log("error", f"Failed → {job.name}", error_msg)
            self.result.errors.append(f"{job.name}: {error_msg}")
            return False

    async def run(
        self,
        jobs: List[SendJob],
        delay: float = 5.0,
        random_range: tuple = None,
        progress_callback: Callable = None,
        log_callback: Callable = None,
    ) -> SendResult:
        """
        Main sending loop.
        progress_callback(current, total, name, success, failed, remaining)
        log_callback(line: str)
        """
        self.reset()
        self.state = SendState.RUNNING
        self.total = len(jobs)
        self.result = SendResult()

        for idx, job in enumerate(jobs, start=1):
            if self._stop_flag:
                remaining = self.total - idx + 1
                self.result.skipped += remaining
                if log_callback:
                    log_callback(f"⏹ Stopped. Skipped {remaining} remaining")
                break

            # Wait if paused
            await self._pause_event.wait()

            if self._stop_flag:
                break

            self.current_index = idx
            self.current_name = job.name

            if progress_callback:
                remaining = self.total - idx + 1
                progress_callback(
                    idx, self.total, job.name,
                    self.result.success, self.result.failed, remaining
                )

            if log_callback:
                log_callback(f"→ Sending to {job.name}...")

            success = await self.send_one(job)

            if success:
                self.result.success += 1
                add_history(job.recipient_id, job.chat_id, job.message, "success")
                if log_callback:
                    log_callback(f"✓ {job.name}")
            else:
                self.result.failed += 1
                self.result.failed_jobs.append(job)
                add_history(job.recipient_id, job.chat_id, job.message, "failed",
                            error=self.result.errors[-1] if self.result.errors else "unknown")
                if log_callback:
                    log_callback(f"✗ {job.name}")

            # Delay (skip after last message)
            if idx < self.total and not self._stop_flag:
                if random_range:
                    wait = random.uniform(random_range[0], random_range[1])
                else:
                    wait = delay

                # Respect pause during delay too
                waited = 0.0
                while waited < wait and not self._stop_flag:
                    await self._pause_event.wait()
                    step = min(0.25, wait - waited)
                    await asyncio.sleep(step)
                    waited += step

        if not self._stop_flag:
            self.state = SendState.FINISHED
        else:
            self.state = SendState.STOPPED

        add_log("info", f"Finished. ✓{self.result.success}  ✗{self.result.failed}  ⏭{self.result.skipped}")
        return self.result


def build_jobs_from_selected(message: str, media_path: str = None) -> List[SendJob]:
    """Create SendJob list from currently selected recipients."""
    selected = get_all_recipients(selected_only=True)
    jobs = []
    for r in selected:
        jobs.append(SendJob(
            chat_id=r["chat_id"],
            recipient_id=r["id"],
            name=r["name"],
            message=message,
            media_path=media_path,
        ))
    return jobs
