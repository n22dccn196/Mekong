"""User-level Windows supervisor for loopback Mekong API and bulletin worker.

This keeps native Python processes managed without a Windows service, WSL, Docker,
Scheduled Task, reboot, or external alert dispatch. Telemetry remains fail-closed.
"""
from __future__ import annotations

import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "artifacts" / "windows-native-live-alert" / "runtime"
LOGS = ROOT / "artifacts" / "windows-native-live-alert" / "logs"
STATE_PATH = RUNTIME / "supervisor.json"
STOP_PATH = RUNTIME / "stop.request"
PORT = int(os.environ.get("MEKONG_API_PORT", "8000"))
MAX_LOG_BYTES = 1_000_000
LOG_BACKUPS = 3
SERVICE_NAMES = ("api", "bulletin_worker")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def _read_state() -> dict:
    try:
        value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_state(value: dict) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(STATE_PATH)


def _service_environment() -> dict[str, str]:
    blocked_markers = ("TOKEN", "SECRET", "BEARER", "PASSWORD", "PASSWD", "CREDENTIAL", "AUTH")
    env = {
        key: value for key, value in os.environ.items()
        if not any(marker in key.upper() for marker in blocked_markers)
    }
    data = ROOT / "artifacts" / "windows-native-live-alert"
    env.update({
        "MEKONG_MRC_DB_PATH": str(data / "mrc.sqlite3"),
        "MEKONG_MRC_ARTIFACT_DIR": str(data / "mrc"),
        "MEKONG_MRC_COVERAGE_PATH": str(data / "mrc" / "station-coverage.json"),
        "MEKONG_MRC_TELEMETRY_AUTH_STATUS": "LIVE_BLOCKED",
        "MEKONG_VN_STATION_SCOPE_PATH": str(ROOT / "config" / "vn_station_scope.json"),
    })
    return env


def _command(name: str) -> list[str]:
    if name == "api":
        return [
            sys.executable, "-m", "uvicorn", "mekong_mlops.api:app",
            "--host", "127.0.0.1", "--port", str(PORT),
        ]
    if name == "bulletin_worker":
        return [sys.executable, "-m", "mekong_mlops.worker"]
    raise ValueError(name)


def _logger(name: str) -> logging.Logger:
    LOGS.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("mekong.native." + name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        handler = RotatingFileHandler(
            LOGS / (name + ".log"),
            maxBytes=MAX_LOG_BYTES,
            backupCount=LOG_BACKUPS,
            encoding="utf-8",
        )
        formatter = logging.Formatter("%(asctime)sZ %(levelname)s %(message)s")
        formatter.converter = time.gmtime
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


def _pump(name: str, stream, level: int) -> None:
    logger = _logger(name)
    for line in iter(stream.readline, ""):
        logger.log(level, line.rstrip())
    stream.close()


def _launch(name: str, state: dict, children: dict, readers: list[threading.Thread]) -> None:
    env = _service_environment()
    process = subprocess.Popen(
        _command(name),
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    children[name] = process
    if process.stdout is not None:
        thread = threading.Thread(
            target=_pump, args=(name, process.stdout, logging.INFO), daemon=True
        )
        thread.start()
        readers.append(thread)
    state["services"][name] = {
        "status": "RUNNING",
        "pid": process.pid,
        "started_at_utc": _utc_now(),
        "restart_count": state["services"].get(name, {}).get("restart_count", 0),
    }
    _write_state(state)


def run_supervisor() -> int:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    current = _read_state()
    if _pid_alive(current.get("manager_pid")):
        return 2
    STOP_PATH.unlink(missing_ok=True)
    state = {
        "status": "RUNNING",
        "manager_pid": os.getpid(),
        "started_at_utc": _utc_now(),
        "bind": "127.0.0.1",
        "port": PORT,
        "external_alert_dispatch": False,
        "telemetry_status": "LIVE_BLOCKED",
        "services": {},
    }
    _write_state(state)
    children: dict[str, subprocess.Popen] = {}
    readers: list[threading.Thread] = []
    restart_at = {name: 0.0 for name in SERVICE_NAMES}
    restart_count = {name: 0 for name in SERVICE_NAMES}
    backoff = {name: 1.0 for name in SERVICE_NAMES}
    for name in SERVICE_NAMES:
        try:
            _launch(name, state, children, readers)
        except Exception as exc:
            _logger(name).exception("initial start failed: %s", type(exc).__name__)
            state["services"][name] = {"status": "RESTARTING", "pid": None, "restart_count": 0}
            restart_at[name] = time.monotonic() + backoff[name]
    while not STOP_PATH.exists():
        for name in SERVICE_NAMES:
            process = children.get(name)
            if process is not None and process.poll() is not None:
                exit_code = process.returncode
                children.pop(name, None)
                restart_count[name] += 1
                state["services"][name] = {
                    "status": "RESTARTING",
                    "pid": None,
                    "last_exit_code": exit_code,
                    "restart_count": restart_count[name],
                }
                _logger(name).warning("process exited; restart scheduled; exit_code=%s", exit_code)
                restart_at[name] = time.monotonic() + backoff[name]
                backoff[name] = min(backoff[name] * 2, 60.0)
            if name not in children and time.monotonic() >= restart_at[name]:
                try:
                    state["services"].setdefault(name, {})["restart_count"] = restart_count[name]
                    _launch(name, state, children, readers)
                    backoff[name] = 1.0
                except Exception as exc:
                    _logger(name).exception("restart failed: %s", type(exc).__name__)
                    restart_at[name] = time.monotonic() + backoff[name]
                    backoff[name] = min(backoff[name] * 2, 60.0)
        state["checked_at_utc"] = _utc_now()
        _write_state(state)
        time.sleep(1)
    state["status"] = "STOPPING"
    _write_state(state)
    for name, process in list(children.items()):
        if process.poll() is None:
            process.terminate()
    for name, process in list(children.items()):
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        state["services"][name] = {
            "status": "STOPPED",
            "pid": None,
            "exit_code": process.returncode,
            "restart_count": restart_count[name],
        }
    state["status"] = "STOPPED"
    state["stopped_at_utc"] = _utc_now()
    _write_state(state)
    STOP_PATH.unlink(missing_ok=True)
    return 0


def start() -> int:
    current = _read_state()
    if _pid_alive(current.get("manager_pid")):
        print(json.dumps({"status": "ALREADY_RUNNING", "state": current}))
        return 0
    RUNTIME.mkdir(parents=True, exist_ok=True)
    STOP_PATH.unlink(missing_ok=True)
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    process = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "run"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    deadline = time.monotonic() + 10
    state = {}
    while time.monotonic() < deadline:
        time.sleep(0.25)
        state = _read_state()
        if state.get("manager_pid") == process.pid and state.get("status") == "RUNNING":
            print(json.dumps({"status": "STARTED", "state": state}))
            return 0
    print(json.dumps({"status": "START_PENDING", "manager_pid": process.pid, "state": state}))
    return 0


def stop() -> int:
    current = _read_state()
    pid = current.get("manager_pid")
    if not _pid_alive(pid):
        print(json.dumps({"status": "STOPPED", "manager_pid": pid}))
        return 0
    RUNTIME.mkdir(parents=True, exist_ok=True)
    STOP_PATH.write_text(_utc_now() + "\n", encoding="utf-8")
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            print(json.dumps({"status": "STOPPED", "manager_pid": pid}))
            return 0
        time.sleep(0.25)
    print(json.dumps({"status": "STOP_TIMEOUT", "manager_pid": pid}))
    return 1


def status() -> int:
    current = _read_state()
    alive = _pid_alive(current.get("manager_pid"))
    if not alive:
        current["status"] = "STOPPED"
        for service in current.get("services", {}).values():
            service["status"] = "STOPPED"
    print(json.dumps({"manager_alive": alive, "state": current}))
    return 0


def main() -> int:
    if os.name != "nt":
        raise SystemExit("This supervisor is for native Windows only")
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        return run_supervisor()
    action = sys.argv[1].lower() if len(sys.argv) > 1 else "status"
    if action == "start":
        return start()
    if action == "stop":
        return stop()
    if action == "status":
        return status()
    raise SystemExit("usage: windows_native_alert_host.py start|stop|status")


if __name__ == "__main__":
    raise SystemExit(main())
