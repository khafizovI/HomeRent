from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Run the Django website and Telegram bot together."

    def add_arguments(self, parser):
        parser.add_argument("--host", default="0.0.0.0", help="Host for Django runserver.")
        parser.add_argument(
            "--port",
            default=str(getattr(settings, "APP_PORT", "8000")),
            help="Port for Django runserver.",
        )
        parser.add_argument(
            "--reload-web",
            action="store_true",
            help="Keep Django autoreload enabled for the web process.",
        )

    def handle(self, *args, **options):
        manage_py = Path(settings.BASE_DIR) / "manage.py"
        host = options["host"]
        port = str(options["port"])
        reload_web = bool(options["reload_web"])

        web_cmd = [sys.executable, str(manage_py), "runserver", f"{host}:{port}"]
        if not reload_web:
            web_cmd.append("--noreload")
        bot_cmd = [sys.executable, str(manage_py), "run_telegram_bot"]

        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        processes = []

        self.stdout.write(
            self.style.SUCCESS(
                f"Starting platform: web on http://{host}:{port} and Telegram bot polling."
            )
        )
        self.stdout.write("Press Ctrl+C once to stop both processes.")

        try:
            web_process = subprocess.Popen(
                web_cmd,
                cwd=settings.BASE_DIR,
                creationflags=creationflags,
            )
            processes.append(("web", web_process))

            bot_process = subprocess.Popen(
                bot_cmd,
                cwd=settings.BASE_DIR,
                creationflags=creationflags,
            )
            processes.append(("bot", bot_process))

            while True:
                for name, process in processes:
                    exit_code = process.poll()
                    if exit_code is not None:
                        message = f"{name} process exited with code {exit_code}."
                        if exit_code == 0:
                            self.stdout.write(message)
                        else:
                            self.stderr.write(message)
                        return
                time.sleep(1)
        except KeyboardInterrupt:
            self.stdout.write("\nStopping web and bot...")
        finally:
            self._shutdown(processes)

    def _shutdown(self, processes: list[tuple[str, subprocess.Popen]]) -> None:
        for _, process in processes:
            if process.poll() is None:
                process.terminate()

        deadline = time.time() + 5
        while time.time() < deadline:
            if all(process.poll() is not None for _, process in processes):
                return
            time.sleep(0.2)

        for _, process in processes:
            if process.poll() is None:
                process.kill()
