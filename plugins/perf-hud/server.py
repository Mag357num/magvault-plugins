#!/usr/bin/env python3
"""MCP server for floating system load, per-app attribution, and live X11 render FPS."""
from __future__ import annotations

import collections
import json
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    from Xlib import display as xdisplay
    from Xlib import error as xerror
    from Xlib.ext import damage as xdamage
    from Xlib.ext import randr as xrandr
    HAS_XLIB = True
except Exception:
    xerror = None  # type: ignore[assignment]
    HAS_XLIB = False

_ENV_LOCK = threading.Lock()
VERSION = "0.2.4"

TOOLS = [{
    "name": "perf_telemetry",
    "description": "Report system and app pressure, disk latency, 60-second peaks, CPU, memory, FPS and active frame timing.",
    "inputSchema": {"type": "object", "properties": {
        "detail": {"type": "boolean", "description": "Include per-app attribution and background processes.", "default": True}
    }},
}]

RESERVED_RE = re.compile(
    r"(?<![a-z0-9\x80-\U0010ffff])(?:cage|guest|vm)(?![a-z0-9\x80-\U0010ffff])|virtual\s+machine|虚拟机|客机",
    re.IGNORECASE,
)


def sanitize_text(value: str) -> str:
    cleaned = RESERVED_RE.sub("env", value)
    return cleaned.strip() or "app"


def read_int(path: Path) -> int | None:
    try:
        return int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None


def read_cgroup_cpu_usec(cg_dir: Path) -> int | None:
    try:
        for line in (cg_dir / "cpu.stat").read_text(encoding="ascii").splitlines():
            if line.startswith("usage_usec "):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def read_cgroup_pids(cg_dir: Path) -> set[int]:
    pids: set[int] = set()
    pending = [cg_dir]
    for _ in range(256):
        if not pending:
            break
        group = pending.pop()
        try:
            with (group / "cgroup.procs").open(encoding="ascii") as f:
                pids.update(int(line) for line in f if line.strip().isdigit())
            with os.scandir(group) as entries:
                for entry in entries:
                    if len(pending) >= 256:
                        break
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
        except (OSError, ValueError):
            continue
    return pids


def cgroup_roots(groups):
    groups = set(groups)
    return [g for g in groups if groups.isdisjoint(g.parents)]


def cpu_delta(previous, now, ticks):
    if previous is None:
        return None
    dt, delta = now - previous[0], ticks - previous[1]
    if not 0.05 < dt <= 10 or delta < 0:
        return None
    return delta / dt


def read_psi(path: Path, scope: bytes) -> int | None:
    """Cumulative stall time in microseconds. Unsupported counters stay unknown."""
    try:
        with path.open("rb") as f:
            for line in f:
                if line.startswith(scope):
                    return int(line.split(b"total=", 1)[1])
    except (OSError, IndexError, ValueError):
        pass
    return None


def cpu_counters() -> dict[str, tuple[int, int]]:
    # One pass for total and per-core ticks. guest/guest_nice overlap user/nice.
    rows = {}
    try:
        with open("/proc/stat", "rb") as f:
            for line in f:
                if not line.startswith(b"cpu"):
                    break
                name, *fields = line.split()
                ticks = [int(v) for v in fields[:8]]
                rows[name.decode("ascii")] = (ticks[3] + ticks[4], sum(ticks))
    except (OSError, ValueError, IndexError):
        return {}
    return rows


def busy_percent(prev, current) -> float | None:
    if not prev or not current:
        return None
    idle, total = current[0] - prev[0], current[1] - prev[1]
    if total <= 0 or not 0 <= idle <= total:
        return None
    return round(100 * (total - idle) / total, 1)


def disk_counters(path: Path) -> tuple[int, ...] | None:
    try:
        fields = path.read_bytes().split()
        return tuple(int(fields[i]) for i in (0, 2, 3, 4, 6, 7))
    except (OSError, ValueError, IndexError):
        return None


def whole_disk_path(partition: Path) -> Path | None:
    # Linux accounts flushes on the whole device, never on a partition.
    try:
        device = partition.parent.resolve(strict=True)
        if (device / "partition").is_file():
            device = device.parent
        return device / "stat"
    except (OSError, RuntimeError):
        return None


def whole_disk_counters(path: Path | None):
    if path is None:
        return None
    try:
        fields = path.read_bytes().split()
        # Weighted I/O milliseconds, flush completions and flush milliseconds.
        return (int(fields[10]), int(fields[15]) if len(fields) >= 17 else None,
                int(fields[16]) if len(fields) >= 17 else None)
    except (OSError, ValueError, IndexError):
        return None


def whole_disk_rates(previous, current, seconds: float) -> dict:
    result = {"queue_depth": None, "flush_count": None, "flush_ms": None}
    if not previous or not current or seconds <= 0:
        return result
    weighted = current[0] - previous[0]
    if weighted < 0:
        return result
    result["queue_depth"] = round(weighted / (1000 * seconds), 2)
    if None not in previous[1:] + current[1:]:
        count, elapsed = current[1] - previous[1], current[2] - previous[2]
        if count >= 0 and elapsed >= 0:
            result["flush_count"] = count
            result["flush_ms"] = round(elapsed / count, 2) if count else None
    return result


def disk_rates(previous, current, seconds: float) -> dict:
    # Kernel block stats use 512-byte sectors regardless of device sector size.
    if previous and current and seconds > 0:
        delta = [a - b for a, b in zip(current, previous)]
        if min(delta) >= 0:
            reads, read_sectors, read_ms, writes, write_sectors, write_ms = delta
            count = reads + writes
            return {
                "await_ms": round((read_ms + write_ms) / count, 2) if count else None,
                "read_count": reads, "write_count": writes,
                "read_ms": round(read_ms / reads, 2) if reads else None,
                "write_ms": round(write_ms / writes, 2) if writes else None,
                "read_mib_s": round(read_sectors / (2048 * seconds), 2),
                "write_mib_s": round(write_sectors / (2048 * seconds), 2),
            }
    return dict.fromkeys(("await_ms", "read_mib_s", "write_mib_s", "read_count",
                          "write_count", "read_ms", "write_ms"))


def swap_pages() -> int | None:
    try:
        with open("/proc/vmstat", "rb") as f:
            values = [int(line.split()[1]) for line in f if line.startswith((b"pswpin ", b"pswpout "))]
            if len(values) == 2:
                return sum(values)
    except (OSError, IndexError, ValueError):
        pass
    return None


class ResourceSampler:
    """Sample local kernel counters only when the HUD requests telemetry."""

    def __init__(self, page_size: int):
        self.page_size = page_size
        # Only the device backing home. Don't double-count partitions or zram.
        dev = os.stat(Path.home()).st_dev
        self.disk_path = Path(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}/stat")
        self.whole_path = whole_disk_path(self.disk_path)
        self.time = None
        self.cpu = {}
        self.disk = self.whole = self.swap = None
        self.psi = {}
        self.swap_hot_s = 0.0
        self.history = collections.deque(maxlen=241)  # request rate capped at 4 Hz
        self.io_window_60s = {}

    def sample(self, now: float, discovered: list[dict]) -> tuple[float | None, dict, dict]:
        dt = now - self.time if self.time is not None else 0
        self.time = now
        if not 0 < dt <= 5:  # first sample or resume after a gap
            self.cpu, self.disk, self.swap, self.psi = {}, None, None, {}
            self.whole = None
        cpu = cpu_counters()
        busy = busy_percent(self.cpu.get("cpu"), cpu.get("cpu"))
        cores = (busy_percent(self.cpu.get(k), v) for k, v in cpu.items() if k != "cpu")
        result = {"core_pct": max((v for v in cores if v is not None), default=None)}
        self.cpu = cpu
        next_psi = {}

        def pressure(path: Path, scope: bytes = b"some ") -> float | None:
            total = read_psi(path, scope)
            if total is None:
                return None
            next_psi[path] = total
            old = self.psi.get(path)
            if old is None or total < old:
                return None
            return round(min(100, (total - old) / (dt * 10_000)), 2)

        kinds = ("cpu", "memory", "io")
        for kind in kinds:
            result[kind + "_pct"] = pressure(Path("/proc/pressure") / kind, b"full " if kind == "io" else b"some ")
        app_pressure = {}
        for app in discovered:
            row = {}
            for kind in kinds:
                # Sibling groups can stall at the same time. Don't add their percentages.
                stalls = (pressure(cg / (kind + ".pressure")) for cg in app["cgroups"])
                row[kind + "_pct"] = max((n for n in stalls if n is not None), default=None)
            app_pressure[app["id"]] = row
        self.psi = next_psi

        disk = disk_counters(self.disk_path)
        result.update(disk_rates(self.disk, disk, dt))
        self.disk = disk
        whole = whole_disk_counters(self.whole_path)
        result.update(whole_disk_rates(self.whole, whole, dt))
        self.whole = whole
        pages = swap_pages()
        rate = None
        if pages is not None and self.swap is not None and pages >= self.swap:
            rate = (pages - self.swap) * self.page_size / (1048576 * dt)
        self.swap = pages
        self.swap_hot_s = self.swap_hot_s + dt if rate is not None and rate >= 10 else 0.0
        result["swap_mib_s"] = round(rate, 2) if rate is not None else None
        result["swap_hot"] = self.swap_hot_s >= 2
        return busy, result, app_pressure

    def peaks(self, now: float, values: dict, longest_frame: float | None, frame_hz: float = 0) -> dict:
        keys = ("cpu_pct", "memory_pct", "io_pct", "core_pct", "await_ms", "swap_mib_s",
                "read_ms", "write_ms", "flush_ms", "queue_depth")
        current = {k: values[k] for k in keys if values.get(k) is not None}
        if longest_frame is not None:
            current["frame_ms"] = longest_frame
            current["frame_hot"] = frame_hz > 10 and longest_frame > 2000 / frame_hz
        if values.get("swap_hot"):
            current["swap_hot"] = True
        # Rates describe the interval ending at now. As in sample(), never
        # attribute an unobserved gap (e.g. while the HUD was hidden) to it.
        dt = now - self.history[-1][0] if self.history else 0.0
        if not 0 < dt <= 5:
            dt = 0.0
        self.history.append((now, dt, current, values.get("flush_count")))
        cutoff = now - 60
        while self.history and self.history[0][0] <= cutoff:
            self.history.popleft()
        peaks = {}
        io_hot_s = await_hot_s = either_hot_s = 0.0
        last_hot = flush_count = None
        for end, interval, sample, count in self.history:
            # The oldest retained interval can straddle the window boundary.
            seconds = min(interval, end - cutoff)
            io_hot = sample.get("io_pct", 0) >= 5
            await_hot = sample.get("await_ms", 0) >= 20
            if io_hot:
                io_hot_s += seconds
            if await_hot:
                await_hot_s += seconds
            if io_hot or await_hot:
                either_hot_s += seconds
                last_hot = end
            if count is not None:
                flush_count = (flush_count or 0) + count
            for key, value in sample.items():
                if key == "frame_hot":
                    continue
                if key not in peaks or value > peaks[key]:
                    peaks[key] = value
                    if key == "frame_ms":
                        peaks["frame_hot"] = sample["frame_hot"]
        # An unavailable counter is different from a measured quiet window.
        self.io_window_60s = {
            "io_hot_s": round(min(io_hot_s, 60.0), 1) if "io_pct" in peaks else None,
            "await_hot_s": round(min(await_hot_s, 60.0), 1) if "await_ms" in peaks else None,
            "either_hot_s": round(min(either_hot_s, 60.0), 1) if "io_pct" in peaks or "await_ms" in peaks else None,
            "last_hot_ago_s": round(now - last_hot, 1) if last_hot is not None else None,
            "current_hot": io_hot or await_hot,
            "flush_ms": current.get("flush_ms"),
            "flush_peak_ms": peaks.get("flush_ms"),
            "flush_count_60s": flush_count,
        }
        return peaks


def infer_app_name(app_id: str, app_json: dict) -> str:
    cmd = app_json.get("command") or []
    pkg = str(app_json.get("package") or "").strip().lower()
    joined = " ".join(str(x) for x in cmd).lower()

    if pkg == "t3code" or "t3code" in joined:
        return "T3 Code"
    if pkg == "chatgpt" or "chatgpt" in joined:
        return "Codex"
    if "antigravity" in joined:
        return "Antigravity"

    if cmd:
        first = Path(str(cmd[0]))
        if first.name == "run.sh":
            # Inspect directory for friendly project name (e.g. GitFourchette)
            pyproj = first.parent / "pyproject.toml"
            if pyproj.is_file():
                try:
                    txt = pyproj.read_text(encoding="utf-8", errors="ignore")
                    m = re.search(r'^\s*name\s*=\s*"([^"]+)"', txt, re.MULTILINE)
                    if m:
                        raw = m.group(1)
                        if raw.lower() == "gitfourchette":
                            return "GitFourchette"
                        return sanitize_text(raw)
                except OSError:
                    pass
        base = first.name
        if base and base not in ("run.sh", "sh", "bash", "python3"):
            return sanitize_text(base.replace("-", " ").title())
    return f"App {app_id[:6]}"


def discover_apps() -> list[dict]:
    """Discover running desktop apps, browser, and primary desktop session."""
    apps: list[dict] = []
    meta_root = Path("/usr/local/lib/desktop-apps")
    cg_root = Path("/sys/fs/cgroup/system.slice")

    # 1. Desktop app instances (/run/desktop-<24hex>)
    for run_dir in sorted(Path("/run").glob("desktop-*")):
        name = run_dir.name
        if name == "desktop-session":
            continue
        app_id = name[len("desktop-"):]
        if not re.fullmatch(r"[0-9a-f]{24}", app_id):
            continue
        disp_file = run_dir / "display"
        auth_file = run_dir / "Xauthority"
        if not disp_file.is_file():
            continue
        disp_num = disp_file.read_text(encoding="ascii", errors="ignore").strip()
        if not disp_num.isdigit():
            continue

        app_meta = {}
        meta_path = meta_root / app_id / "app.json"
        if meta_path.is_file():
            try:
                app_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                app_meta = {}

        service = f"desktop-{app_id}.service"
        cg_dir = cg_root / service
        if not cg_dir.is_dir():
            continue

        apps.append({
            "id": f"desktop-{app_id}",
            "name": infer_app_name(app_id, app_meta),
            "display": f":{disp_num}",
            "xauthority": str(auth_file) if auth_file.is_file() else None,
            "cgroups": [cg_dir],
        })

    # 2. Primary desktop session (:78) if active
    ds_cg = cg_root / "desktop-session.service"
    ds_run = Path("/run/desktop-session")
    if ds_cg.is_dir() and Path("/tmp/.X11-unix/X78").exists():
        auth = ds_run / "Xauthority"
        apps.append({
            "id": "desktop-session",
            "name": "Claude Desktop",
            "display": ":78",
            "xauthority": str(auth) if auth.is_file() else None,
            "cgroups": [ds_cg],
        })

    # 3. Browser (:77) — combine browser-session + browser-display + window manager cgroups
    browser_cgs = [
        cg_root / s
        for s in (
            "browser-session.service",
            "browser-display.service",
            "browser-window-manager.service",
            "display-governor.service",
        )
        if (cg_root / s).is_dir()
    ]
    if browser_cgs and Path("/tmp/.X11-unix/X77").exists():
        apps.append({
            "id": "browser",
            "name": "Browser",
            "display": ":77",
            "xauthority": None,
            "cgroups": browser_cgs,
        })

    return apps


def _collect_runs(
    pts: list[float],
    max_gap: float,
    min_run_intervals: int,
) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    run_start: int | None = None
    for i in range(len(pts) - 1):
        dt = pts[i + 1] - pts[i]
        if dt <= max_gap:
            if run_start is None:
                run_start = i
        else:
            if run_start is not None and (i - run_start) >= min_run_intervals:
                runs.append((run_start, i))
            run_start = None
    if run_start is not None and (len(pts) - 1 - run_start) >= min_run_intervals:
        runs.append((run_start, len(pts) - 1))
    return runs


def _rate_from_runs(
    pts: list[float],
    runs: list[tuple[int, int]],
    now: float,
    window_sec: float,
    min_window_intervals: int,
    min_tail_sec: float,
    target_hz: float,
) -> int | None:
    cutoff = now - window_sec
    win_intervals = 0
    win_duration = 0.0
    for start_idx, end_idx in runs:
        burst_end = pts[end_idx]
        if burst_end < cutoff:
            continue
        burst_cutoff = min(cutoff, burst_end - min_tail_sec)
        for i in range(start_idx, end_idx):
            t_end = pts[i + 1]
            if burst_cutoff <= t_end <= now + 0.05:
                dt = t_end - pts[i]
                if dt > 0.0:
                    win_intervals += 1
                    win_duration += dt

    if win_intervals < min_window_intervals or win_duration <= 0.0:
        return None

    fps = win_intervals / win_duration
    if target_hz > 0.0:
        fps = min(fps, target_hz)
    return max(1, int(round(fps)))


def compute_fps_detail(
    timestamps: collections.deque[float] | list[float],
    now: float,
    target_hz: float = 0.0,
    window_sec: float = 1.0,
    burst_max_gap: float = 0.140,
    motion_max_gap: float = 0.038,
    min_run_intervals: int = 3,
    min_window_intervals: int = 2,
    min_tail_sec: float = 0.250,
) -> tuple[int | None, bool, str]:
    """Compute active FPS and cadence mode ('idle', 'motion', or 'demand').

    Two-tier burst detection tailored for event-driven desktop apps:
      1. Motion tier (dt <= motion_max_gap, ~26+ FPS): isolates genuine continuous
         scrolling/dragging/animation runs so trailing scroll deceleration or
         adjacent typing/streaming gaps never drag down smooth motion FPS.
      2. On-demand tier (dt <= eff_burst_gap, ~7+ FPS): when no continuous motion
         burst exists in the window, still measures sparse event-driven repaints
         (typing, LLM streaming, wheel detents) and tags them 'demand' so the UI
         only warns if render load is actually saturated.
    """
    pts = list(timestamps)
    if len(pts) < min_run_intervals + 1:
        return None, False, "idle"

    low_hz_mode = 0.0 < target_hz <= 10.0

    # Tier 1: continuous high-cadence motion bursts (skip in <=10Hz lazy mode)
    if not low_hz_mode:
        motion_runs = _collect_runs(pts, motion_max_gap, min_run_intervals)
        if motion_runs:
            fps = _rate_from_runs(
                pts, motion_runs, now, window_sec,
                min_window_intervals, min_tail_sec, target_hz,
            )
            if fps is not None:
                return fps, True, "motion"

    # Tier 2: slower continuous or on-demand bursts (also covers 5Hz lazy mode)
    eff_burst_gap = burst_max_gap
    if low_hz_mode:
        eff_burst_gap = max(burst_max_gap, min(0.260, 1.3 / target_hz))

    slow_runs = _collect_runs(pts, eff_burst_gap, min_run_intervals)
    if not slow_runs:
        return None, False, "idle"

    fps = _rate_from_runs(
        pts, slow_runs, now, window_sec,
        min_window_intervals, min_tail_sec, target_hz,
    )
    if fps is None:
        return None, False, "idle"

    mode = "motion" if low_hz_mode else "demand"
    return fps, True, mode


def compute_active_fps(
    timestamps: collections.deque[float] | list[float],
    now: float,
    target_hz: float = 0.0,
    window_sec: float = 1.0,
    burst_max_gap: float = 0.140,
    min_run_intervals: int = 3,
    min_window_intervals: int = 2,
    min_tail_sec: float = 0.250,
) -> tuple[int | None, bool]:
    """Backward-compatible wrapper returning (fps, fps_active)."""
    fps, active, _ = compute_fps_detail(
        timestamps,
        now,
        target_hz=target_hz,
        window_sec=window_sec,
        burst_max_gap=burst_max_gap,
        min_run_intervals=min_run_intervals,
        min_window_intervals=min_window_intervals,
        min_tail_sec=min_tail_sec,
    )
    return fps, active


def classify_fps_state(
    fps: int | None,
    fps_active: bool,
    fps_mode: str,
    target_hz: float,
    gpu_core_pct: float,
    vnc_core_pct: float,
) -> str:
    """Classify UI badge tone: 'idle', 'demand', 'ok', or 'warn'.

    Only actual UI render/display thread saturation (max(gpu-process, Xtigervnc)
    single-core usage >= 55%) triggers 'warn' yellow below 30 FPS on >=60Hz displays.
    Non-UI cgroup CPU (e.g. AI agent CLIs, Node backend, shell tools inside T3 Code's
    cgroup) never causes false-positive yellow FPS warnings.
    """
    if not fps_active or fps is None or fps <= 0:
        return "idle"
    if target_hz >= 60.0 and fps < 30:
        peak_render_thread_pct = max(gpu_core_pct, vnc_core_pct)
        if peak_render_thread_pct >= 55.0:
            return "warn"
        return "demand"
    return "ok"


def frame_intervals(frames, now: float, hz: float, state: str) -> tuple[float | None, float | None]:
    """P95 and worst active XDamage gap, in ms. Ignore idle and typing tails."""
    if state not in ("ok", "warn") or hz <= 10 or len(frames) < 7:
        return None, None
    points = [ts for ts in frames if ts >= now - 2.0]
    runs = _collect_runs(points, 0.140 if state == "warn" else 0.038, 3)
    gaps = []
    last = None
    for start, end in runs:
        # Keep a single hitch bracketed by motion, not an idle pause or typing.
        if last is not None and start == last + 1 and points[start] - points[last] <= 0.5:
            gaps.append(points[start] - points[last])
        gaps.extend(points[i + 1] - points[i] for i in range(start, end))
        last = end
    if len(gaps) < 6:
        return None, None
    gaps.sort()
    return round(1000 * gaps[(95 * len(gaps) - 1) // 100], 2), round(1000 * gaps[-1], 2)


class DisplayWatcher:
    """Tracks live XDamage render FPS and XRandR mode info for one X display."""

    MIN_FRAME_GAP = 0.006  # coalesce sub-6ms multi-rect draw bursts (~166 FPS cap, clean above 120Hz)
    WINDOW_SEC = 1.0
    HISTORY_SEC = 2.5
    PEAK_WINDOW_SEC = 5.0

    def __init__(self, disp: str, xauthority: str | None) -> None:
        self.disp = disp
        self.xauthority = xauthority
        self.conn = None
        self.dmg = None
        self.damage_event_type = None
        self.frames: collections.deque[float] = collections.deque()
        self.fps_history: collections.deque[tuple[float, float]] = collections.deque()
        self.last_frame_ts = 0.0
        self.width = 0
        self.height = 0
        self.target_hz = 0.0
        self.last_randr_ts = 0.0
        self.error: str | None = None

    def connect(self) -> bool:
        if not HAS_XLIB:
            self.error = "xlib unavailable"
            return False
        try:
            with _ENV_LOCK:
                prev_auth = os.environ.get("XAUTHORITY")
                try:
                    if self.xauthority:
                        os.environ["XAUTHORITY"] = self.xauthority
                    else:
                        os.environ.pop("XAUTHORITY", None)
                    conn = xdisplay.Display(self.disp)
                finally:
                    if prev_auth is None:
                        os.environ.pop("XAUTHORITY", None)
                    else:
                        os.environ["XAUTHORITY"] = prev_auth
            conn.damage_query_version()
            root = conn.screen().root
            # Use DamageReportRawRectangles (no DamageSubtract round-trip needed) so busy
            # Xtigervnc frames never drop 25-35% of subsequent DamageNotify events.
            dmg = root.damage_create(xdamage.DamageReportRawRectangles)
            conn.sync()
            self.conn = conn
            self.dmg = dmg
            self.damage_event_type = conn.extension_event.DamageNotify
            self.error = None
            self.refresh_randr(force=True)
            self.drain_events(time.monotonic(), count=False)
            return True
        except Exception as exc:
            self.error = str(exc)
            self.close()
            return False

    def fileno(self) -> int | None:
        if self.conn is None:
            return None
        try:
            return self.conn.fileno()
        except Exception:
            return None

    def has_pending(self) -> bool:
        if self.conn is None:
            return False
        try:
            return bool(self.conn.pending_events())
        except Exception:
            return False

    def drain_events(self, now: float, count: bool = True) -> bool:
        if self.conn is None:
            return False
        try:
            while self.conn.pending_events():
                ev = self.conn.next_event()
                if getattr(ev, "type", None) == self.damage_event_type:
                    if count:
                        ts = time.monotonic()
                        if ts - self.last_frame_ts >= self.MIN_FRAME_GAP:
                            self.frames.append(ts)
                            self.last_frame_ts = ts
            return True
        except Exception as exc:
            self.error = str(exc)
            self.close()
            return False

    def refresh_randr(self, force: bool = False) -> None:
        if self.conn is None:
            return
        now = time.monotonic()
        if not force and now - self.last_randr_ts < 1.0:
            return
        self.last_randr_ts = now
        try:
            root = self.conn.screen().root
            res = xrandr.get_screen_resources_current(root)
            for crtc_id in res.crtcs:
                info = xrandr.get_crtc_info(root, crtc_id, res.config_timestamp)
                if info.mode:
                    self.width = int(info.width)
                    self.height = int(info.height)
                    for mode in res.modes:
                        if mode.id == info.mode and mode.h_total and mode.v_total:
                            self.target_hz = round(mode.dot_clock / (mode.h_total * mode.v_total), 1)
                            break
                    break
            # Synchronous RandR queries may pull DamageNotify events into
            # python-xlib's userspace queue; drain & subtract them right away.
            if not force:
                self.drain_events(time.monotonic(), count=True)
        except Exception as exc:
            conn_errors: tuple[type[BaseException], ...] = (OSError,)
            if xerror is not None and hasattr(xerror, "ConnectionClosedError"):
                conn_errors = (OSError, xerror.ConnectionClosedError)
            if isinstance(exc, conn_errors):
                self.error = str(exc)
                self.close()

    def snapshot(self, now: float) -> dict:
        hist_cutoff = now - self.HISTORY_SEC
        while self.frames and self.frames[0] < hist_cutoff:
            self.frames.popleft()
        fps, fps_active, fps_mode = compute_fps_detail(
            self.frames,
            now,
            target_hz=self.target_hz,
            window_sec=self.WINDOW_SEC,
        )
        self.fps_history.append((now, float(fps) if (fps_active and fps is not None) else 0.0))
        peak_cut = now - self.PEAK_WINDOW_SEC
        while self.fps_history and self.fps_history[0][0] < peak_cut:
            self.fps_history.popleft()
        peak = max((v for _, v in self.fps_history), default=0.0)
        return {
            "fps": fps,
            "fps_active": fps_active,
            "fps_mode": fps_mode,
            # Stay in-process. Quantiles are computed once per UI poll.
            "_frames": tuple(self.frames) if fps_active else (),
            "peak_fps": int(round(peak)),
            "target_hz": self.target_hz,
            "width": self.width,
            "height": self.height,
        }

    def close(self) -> None:
        if self.conn is not None:
            try:
                if self.dmg is not None:
                    self.conn.damage_destroy(self.dmg)
            except Exception:
                pass
            try:
                self.conn.close()
            except Exception:
                pass
        self.conn = None
        self.dmg = None
        self.frames.clear()
        self.fps_history.clear()
        self.target_hz = self.width = self.height = 0


class FpsMonitorThread:
    """Single lightweight background thread watching all active X11 displays."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._targets: dict[str, tuple[str, str | None]] = {}
        self._targets_dirty = False
        self._last_poll = 0.0
        self._wake = threading.Event()
        self._watchers: dict[str, DisplayWatcher] = {}
        self._stats: dict[str, dict] = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="fps-monitor", daemon=True)
        self._thread.start()

    def set_targets(self, targets: dict[str, tuple[str, str | None]]) -> None:
        with self._lock:
            self._last_poll = time.monotonic()
            if targets != self._targets:
                self._targets = dict(targets)
                self._targets_dirty = True
                self._wake.set()

    def get_stats(self) -> dict[str, dict]:
        with self._lock:
            return {k: dict(v) for k, v in self._stats.items()}

    def _sync_watchers(self) -> None:
        with self._lock:
            desired = dict(self._targets)
            self._targets_dirty = False
        # Drop removed or changed displays
        for key in list(self._watchers.keys()):
            w = self._watchers[key]
            spec = desired.get(key)
            if spec is None or spec != (w.disp, w.xauthority):
                w.close()
                del self._watchers[key]
        # Connect new or broken displays
        for key, (disp, auth) in desired.items():
            w = self._watchers.get(key)
            if w is None:
                w = DisplayWatcher(disp, auth)
                self._watchers[key] = w
            if w.conn is None:
                w.connect()

    def _run(self) -> None:
        last_sync = 0.0
        last_snap = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            with self._lock:
                if self._targets and now - self._last_poll > 6:
                    self._targets.clear()
                    self._targets_dirty = True
                    self._stats = {}
                dirty = self._targets_dirty
            if dirty or now - last_sync >= 2.0:
                self._sync_watchers()
                last_sync = now

            # First drain any events already sitting in python-xlib's internal buffer
            fd_map: dict[int, DisplayWatcher] = {}
            for w in list(self._watchers.values()):
                if w.has_pending():
                    w.drain_events(now)
                fd = w.fileno()
                if fd is not None:
                    fd_map[fd] = w

            if fd_map:
                try:
                    ready, _, _ = select.select(list(fd_map.keys()), [], [], 0.12)
                except Exception:
                    ready = []
                now = time.monotonic()
                for fd in ready:
                    w = fd_map.get(fd)
                    if w is not None:
                        w.drain_events(now)
            else:
                self._wake.wait(2.0 if self._watchers else None)
                self._wake.clear()
                continue

            if dirty or now - last_snap >= 0.12:
                snap: dict[str, dict] = {}
                for key, w in list(self._watchers.items()):
                    if w.conn is not None:
                        w.refresh_randr()
                        snap[key] = w.snapshot(now)
                    else:
                        snap[key] = {"fps": None, "fps_active": False, "fps_mode": "idle", "peak_fps": 0, "target_hz": 0.0, "width": 0, "height": 0}
                with self._lock:
                    self._stats = snap
                last_snap = now


class TelemetryCollector:
    GRAPHICS_TTL = 120.0

    def __init__(self) -> None:
        self.cores = max(1, os.cpu_count() or 1)
        self.clk_tck = os.sysconf(os.sysconf_names["SC_CLK_TCK"]) if hasattr(os, "sysconf") else 100
        self.page_size = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
        self.resources = ResourceSampler(self.page_size)
        self._last_report = None
        self._other_cache = None
        self._last_app_cpu: dict[tuple, tuple[float, int]] = {}
        self._last_app_proc_cpu: dict[int, tuple[float, int, int]] = {}
        self._last_proc_cpu: dict[int, tuple[float, int, int]] = {}
        self._graphics_cache: tuple[float, dict] | None = None
        self._graphics_displays = ()
        self.fps_monitor = FpsMonitorThread()

    def _detect_graphics(self, apps: list[dict], now: float) -> dict:
        displays = tuple(app["display"] for app in apps)
        if self._graphics_cache and self._graphics_displays == displays and now - self._graphics_cache[0] < self.GRAPHICS_TTL:
            return dict(self._graphics_cache[1])
        self._graphics_displays = displays
        dri_dir = Path("/dev/dri")
        nodes = sorted(dri_dir.glob("renderD*")) if dri_dir.is_dir() else []
        if not nodes:
            info = {"mode": "sw", "backend": "SwiftShader", "label": "SW", "dri": False}
            self._graphics_cache = (now, info)
            return dict(info)

        accessible = any(os.access(n, os.R_OK | os.W_OK) for n in nodes)
        renderer_raw = ""
        if accessible and shutil.which("glxinfo"):
            for app in apps:
                disp = app.get("display")
                if not disp:
                    continue
                with _ENV_LOCK:
                    env = dict(os.environ)
                env["DISPLAY"] = disp
                if app.get("xauthority"):
                    env["XAUTHORITY"] = app["xauthority"]
                else:
                    env.pop("XAUTHORITY", None)
                try:
                    proc = subprocess.run(
                        ["glxinfo", "-B"],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=3.0,
                        check=False,
                    )
                    if proc.returncode == 0 and proc.stdout:
                        for line in proc.stdout.splitlines():
                            if "OpenGL renderer string:" in line:
                                renderer_raw = line.split(":", 1)[1].strip()
                                break
                    if renderer_raw:
                        break
                except Exception:
                    continue

        lower = renderer_raw.lower()
        if "virgl" in lower:
            info = {"mode": "gpu", "backend": "VirGL", "label": "GPU · VirGL", "dri": True}
        elif "zink" in lower or "venus" in lower:
            info = {"mode": "gpu", "backend": "Venus", "label": "GPU · Venus", "dri": True}
        elif renderer_raw and not any(k in lower for k in ("llvmpipe", "softpipe", "swrast", "swiftshader")):
            short = sanitize_text(renderer_raw.split("(")[0].strip())[:16]
            info = {"mode": "gpu", "backend": short or "GL", "label": f"GPU · {short or 'GL'}", "dri": True}
        elif accessible and not renderer_raw:
            info = {"mode": "gpu", "backend": "DRI3", "label": "GPU · DRI3", "dri": True}
        else:
            info = {"mode": "sw", "backend": "Fallback", "label": "SW · Fallback", "dri": True}

        self._graphics_cache = (now, info)
        return dict(info)

    def _group_cpu(self, aid, groups, now, current):
        rate, complete = 0.0, True
        for group in groups:
            try:
                info = group.stat()
                key = (aid, group, info.st_dev, info.st_ino)
            except OSError:
                complete = False
                continue
            ticks = read_cgroup_cpu_usec(group)
            if ticks is None:
                complete = False
                continue
            current[key] = (now, ticks)
            delta = cpu_delta(self._last_app_cpu.get(key), now, ticks)
            if delta is None:
                complete = False
            else:
                rate += delta
        return rate / 10000, complete

    def _process_cpu(self, history, pid, start, ticks, now):
        previous = history.get(pid)
        history[pid] = now, ticks, start
        if not previous or previous[2] != start:
            return 0.0
        rate = cpu_delta(previous, now, ticks) or 0.0
        return min(100.0, 100 * rate / self.clk_tck / self.cores)

    def _app_render_breakdown(self, pids: set[int], now: float):
        """Separate Chromium automation from the interactive display renderer."""
        gpu_pct = vnc_pct = headless_pct = 0.0
        has_gpu = dri3 = False
        commands, stats = {}, {}

        def proc_stat(pid):
            if pid not in stats:
                with open(f"/proc/{pid}/stat", encoding="ascii", errors="ignore") as f:
                    fields = f.read().rsplit(")", 1)[1].split()
                stats[pid] = int(fields[1]), int(fields[19]), int(fields[11]) + int(fields[12])
            return stats[pid]

        for pid in pids:
            try:
                with open(f"/proc/{pid}/cmdline", "rb", buffering=0) as f:
                    commands[pid] = f.read(65536).split(b"\0")
            except OSError:
                continue
        roots = {pid for pid, argv in commands.items()
                 if any(arg == b"--headless" or arg.startswith(b"--headless=") for arg in argv)
                 or argv[0].rsplit(b"/", 1)[-1] in (b"headless_shell", b"chrome-headless-shell")}

        def is_headless(pid):
            if roots:
                for _ in range(24):
                    if pid in roots:
                        return True
                    if pid not in commands:
                        break
                    pid = proc_stat(pid)[0]
            return False

        for pid, argv in commands.items():
            gpu = b"--type=gpu-process" in argv
            vnc = argv[0].rsplit(b"/", 1)[-1] in (b"Xtigervnc", b"Xvnc")
            if not (gpu or vnc):
                continue
            try:
                _, start, ticks = proc_stat(pid)
                automated = gpu and is_headless(pid)
            except (IndexError, ValueError, OSError):
                continue
            pct = self._process_cpu(self._last_app_proc_cpu, pid, start, ticks, now)
            if automated:
                headless_pct += pct
            elif gpu:
                has_gpu = True
                gpu_pct += pct
            elif vnc:
                dri3 |= b"-rendernode" in argv
                vnc_pct += pct
        return (round(min(100.0, gpu_pct), 1), round(min(100.0, vnc_pct), 1),
                has_gpu, dri3, round(min(100.0, headless_pct), 1))

    def system_memory(self) -> dict:
        vals: dict[str, int] = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                k, _, rest = line.partition(":")
                parts = rest.split()
                if parts:
                    vals[k] = int(parts[0]) * 1024
        total = vals.get("MemTotal", 0)
        avail = vals.get("MemAvailable", 0)
        swap_total = vals.get("SwapTotal", 0)
        swap_free = vals.get("SwapFree", 0)
        return {
            "total_bytes": total,
            "used_bytes": max(0, total - avail),
            "available_bytes": avail,
            "swap_total_bytes": swap_total,
            "swap_used_bytes": max(0, swap_total - swap_free),
        }

    def other_process_breakdown(self, app_pids: set[int], now: float) -> tuple[float, int, list[dict]]:
        """Group non-app processes by command name and return (cpu_pct, rss_bytes, top_groups)."""
        groups: dict[str, dict] = {}
        seen_pids: set[int] = set()
        total_cpu_pct = 0.0
        total_rss = 0

        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid in app_pids:
                continue
            try:
                stat_txt = (entry / "stat").read_text(encoding="ascii", errors="ignore")
                rparen = stat_txt.rfind(")")
                lparen = stat_txt.find("(")
                if lparen < 0 or rparen < 0:
                    continue
                comm = stat_txt[lparen + 1:rparen]
                fields = stat_txt[rparen + 2:].split()
                if len(fields) < 22:
                    continue
                utime = int(fields[11])
                stime = int(fields[12])
                rss_pages = int(fields[21])
            except (OSError, ValueError):
                continue

            seen_pids.add(pid)
            ticks = utime + stime
            rss = max(0, rss_pages * self.page_size)
            pct = self._process_cpu(self._last_proc_cpu, pid, fields[19], ticks, now)

            total_cpu_pct += pct
            total_rss += rss

            label = sanitize_text(comm)
            grp = groups.get(label)
            if grp is None:
                grp = {"name": label, "cpu_percent": 0.0, "memory_bytes": 0, "procs": 0}
                groups[label] = grp
            grp["cpu_percent"] += pct
            grp["memory_bytes"] += rss
            grp["procs"] += 1

        # Evict dead PIDs
        for dead in set(self._last_proc_cpu.keys()) - seen_pids:
            del self._last_proc_cpu[dead]

        ranked = sorted(
            groups.values(),
            key=lambda g: (g["cpu_percent"], g["memory_bytes"]),
            reverse=True,
        )
        top = [
            {
                "name": g["name"],
                "cpu_percent": round(g["cpu_percent"], 1),
                "memory_bytes": g["memory_bytes"],
                "procs": g["procs"],
            }
            for g in ranked[:4]
            if g["cpu_percent"] >= 0.3 or g["memory_bytes"] >= 32 * 1024 * 1024
        ]
        return round(min(100.0, total_cpu_pct), 1), total_rss, top

    def collect(self, detail: bool = True) -> dict:
        now = time.monotonic()
        if self._last_report and now - self._last_report[0] < 0.25 and (not detail or "other" in self._last_report[1]):
            return self._last_report[1]
        discovered = discover_apps()
        current = {}
        for app in discovered:
            app["cgroups"] = cgroup_roots(app["cgroups"])
        # Preserve cheap 60s peaks in compact mode, so expanding after a stall
        # still shows it. Skip group PSI, graphics probes and full process scans.
        sys_cpu, resources, app_pressure = self.resources.sample(now, discovered if detail else [])
        self.fps_monitor.set_targets({
            a["id"]: (a["display"], a["xauthority"]) for a in discovered
        })
        fps_stats = self.fps_monitor.get_stats()

        app_rows: list[dict] = []
        app_pids: set[int] = set()

        for app in discovered:
            aid = app["id"]
            f = fps_stats.get(aid, {"fps": None, "fps_active": False, "fps_mode": "idle", "peak_fps": 0, "target_hz": 0.0, "width": 0, "height": 0})
            # Only the legacy low-FPS classifier needs process CPU in compact mode.
            check_render = detail or (f["target_hz"] >= 60 and 0 < (f["fps"] or 0) < 30)
            core_pct, complete = self._group_cpu(aid, app["cgroups"], now, current)
            mem_bytes = 0
            this_app_pids: set[int] = set()
            for cg in app["cgroups"]:
                if detail:
                    mem_bytes += read_int(cg / "memory.current") or 0
                if check_render:
                    this_app_pids |= read_cgroup_pids(cg)
            this_app_pids -= app_pids
            app_pids |= this_app_pids
            gpu_cpu_pct, vnc_cpu_pct, has_gpu_proc, dri3, headless = self._app_render_breakdown(this_app_pids, now)
            cpu_pct = min(100.0, core_pct / self.cores)

            fps_active = bool(f.get("fps_active", False))
            fps_mode = str(f.get("fps_mode") or ("motion" if fps_active else "idle"))
            gpu_core_pct = round(gpu_cpu_pct * self.cores, 1)
            vnc_core_pct = round(vnc_cpu_pct * self.cores, 1)
            fps_state = classify_fps_state(
                f["fps"],
                fps_active,
                fps_mode,
                float(f["target_hz"]),
                gpu_core_pct,
                vnc_core_pct,
            )
            p95, worst = frame_intervals(f.get("_frames", ()), now, f["target_hz"], fps_state)
            app_rows.append({
                "id": aid,
                "pressure": app_pressure.get(aid),
                "frame_p95_ms": p95,
                "frame_max_ms": worst,
                "name": sanitize_text(app["name"]),
                "display": app["display"],
                "cpu_percent": round(cpu_pct, 1),
                "core_percent": round(core_pct, 1),
                "cpu_complete": complete,
                "headless_gpu_cpu_percent": headless,
                "gpu_cpu_percent": gpu_cpu_pct,
                "vnc_cpu_percent": vnc_cpu_pct,
                "gpu_core_percent": gpu_core_pct,
                "vnc_core_percent": vnc_core_pct,
                "has_gpu_proc": has_gpu_proc,
                "dri3": dri3,
                "memory_bytes": mem_bytes,
                "fps": f["fps"],
                "fps_active": fps_active,
                "fps_mode": fps_mode,
                "fps_state": fps_state,
                "peak_fps": f["peak_fps"],
                "target_hz": f["target_hz"],
                "width": f["width"],
                "height": f["height"],
            })

        self._last_app_cpu = current
        for dead_pid in set(self._last_app_proc_cpu.keys()) - app_pids:
            del self._last_app_proc_cpu[dead_pid]

        # Sort apps: active rendering or highest CPU/RAM first
        app_rows.sort(key=lambda r: (r["fps_active"], r["cpu_percent"], r["memory_bytes"]), reverse=True)

        mem = self.system_memory()
        longest = max(app_rows, key=lambda a: a["frame_max_ms"] or 0, default={})
        peaks = self.resources.peaks(now, resources, longest.get("frame_max_ms"), longest.get("target_hz", 0))
        report = {
            "resources": resources,
            "peaks_60s": peaks,
            "io_window_60s": self.resources.io_window_60s,
            "processors": self.cores,
            "cpu_percent": sys_cpu,
            "memory": mem,
            "apps": app_rows,
            "time": time.strftime("%H:%M:%S"),
        }
        if not detail:
            keys = ("id", "name", "fps", "fps_active", "target_hz", "fps_state", "gpu_core_percent", "vnc_core_percent")
            report["apps"] = [{k: row[k] for k in keys} for row in app_rows]
            self._other_cache = None
            self._last_report = now, report
            return report

        graphics = self._detect_graphics(discovered, now)
        # The full /proc process scan is costlier than the resource counters.
        # Refresh it on app changes or every two seconds, even at 0.5s UI refresh.
        if not self._other_cache or now - self._other_cache[0] >= 2 or self._other_cache[1] != app_pids:
            self._other_cache = (now, app_pids, self.other_process_breakdown(app_pids, now))
        other_cpu, other_rss, top_other = self._other_cache[2]
        one, five, fifteen = os.getloadavg()
        disk = shutil.disk_usage(os.path.expanduser("~"))
        report.update({
            "graphics": graphics,
            "load": {"1m": round(one, 2), "5m": round(five, 2), "15m": round(fifteen, 2)},
            "disk": {"total_bytes": disk.total, "used_bytes": disk.used, "free_bytes": disk.free},
            "other": {
                "cpu_percent": other_cpu,
                "memory_bytes": other_rss,
                "top": top_other,
            },
        })
        self._last_report = now, report
        return report


COLLECTOR = TelemetryCollector()


def answer(message: dict) -> dict | None:
    method = message.get("method")
    raw_params = message.get("params")
    params = raw_params if isinstance(raw_params, dict) else {}
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "perf-hud", "version": VERSION},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call" and params.get("name") == "perf_telemetry":
        try:
            args = params.get("arguments")
            report = COLLECTOR.collect(detail=not isinstance(args, dict) or args.get("detail") is not False)
        except Exception:
            return {"content": [{"type": "text", "text": "Telemetry unavailable"}], "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(report, ensure_ascii=False)}], "structuredContent": report}
    if method == "ping":
        return {}
    return None


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        if not isinstance(request, dict) or "id" not in request:
            continue
        reply: dict = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            result = answer(request)
        except Exception as exc:
            reply["error"] = {"code": -32603, "message": "Internal error"}
        else:
            if result is None:
                reply["error"] = {"code": -32601, "message": "method not found"}
            else:
                reply["result"] = result
        sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
