"""Auto-cooling / thermal & resource guard for the 24/7 laptop kit.

Samples CPU load, memory pressure, disk fullness and (when the OS exposes it)
package temperature, then classifies the machine:

    normal    — everything under the throttle thresholds
    throttled — sustained load/heat: heavy background work must back off
    critical  — extreme load/heat: back off AND page the Owner via the report

Outputs ``runtime/thermal-guard.json`` every run, and maintains the control
flag ``runtime/THROTTLE.flag``: present while throttled/critical, removed when
back to normal. The worker honors the flag (longer cycles, staging audit
skipped); the flag carries no payload — one line stating the reason.

State transitions append a hash-chain receipt (best effort, never fatal).

Sampling is stdlib-only, zero network, no admin rights:
* Windows: ``wmic`` (cpu load %, OS memory, logicaldisk free %) + the WMI
  thermal zone (deci-Kelvin → °C) when present. Many laptops expose no thermal
  zone — then ``temp_c`` is ``null`` with ``temp_source: unavailable`` and the
  guard runs on load alone. That is honest degradation, not a failure.
* Linux: /proc/stat (cpu %), /proc/meminfo, shutil.disk_usage,
  /sys/class/thermal (first readable temp, µ°C → °C).
* Anything else: load signals ``unknown``; disk via shutil only.

Thresholds (percent unless noted): CPU 70/85, memory 80/90, disk 90/95,
temp 75/85 °C, battery <=15% on battery power throttles (desktops without a
battery report ``unknown`` and never throttle on power). A single hot sample
does not throttle: the guard requires the previous report (if fresh,
<15 min) to agree, otherwise it reports ``watching`` and waits for
confirmation. No flapping, no false alarms.

v11.11 also samples power (AC/battery + charge %) and enforces temp
hygiene: the kit-owned ``runtime/scratch/`` folder is capped at 128 MB —
oldest regular files first, symlinks never followed nor deleted, every
removal counted in the report. Nothing outside ``runtime/scratch/`` is
ever touched by the hygiene pass.

v11.14 names the hunger: the report carries the top-5 RAM consumers by
process name (``sample.top_processes``) and a safe, self-only memory relief
pass (``memory_relief``): our own interpreter's ``gc.collect()`` plus, on
Windows, ``EmptyWorkingSet`` on OUR OWN process handle only. It never kills,
never suspends, never touches any other process — user apps are sacred. Relief
runs only when memory pressure is at/above the warn line; every run reports
before/after mem % honestly, including when relief changed nothing.

v11.16 reports virtual RAM health (``sample.pagefile``): the Windows pagefile
list with current/peak use, or Linux swap totals — strictly read-only, the
guard never resizes, moves, or disables anything. When RAM sits at/above the
warn line with no pagefile/swap at all, the report carries the info-only note
``virtual_ram_absent_on_low_ram``; throttle levels are untouched by it.

Exit code is always 0 when the report is written (truth lives in ``state``);
1 only when the report itself cannot be written.

Usage (Owner laptop — Task Scheduler every 15 minutes is enough):
    python -I -B app/scripts/thermal_guard.py --once
"""
from __future__ import annotations

import gc
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "KHATTRI_THERMAL_GUARD_V1"
REPORT_NAME = "thermal-guard.json"
THROTTLE_FLAG = "THROTTLE.flag"

CPU_WARN, CPU_CRIT = 70.0, 85.0
MEM_WARN, MEM_CRIT = 80.0, 90.0
DISK_WARN, DISK_CRIT = 90.0, 95.0
TEMP_WARN_C, TEMP_CRIT_C = 75.0, 85.0
BATTERY_LOW_PCT = 15.0
CONFIRM_SECONDS = 15 * 60
HYGIENE_CAP_BYTES = 128 * 1024 * 1024
HYGIENE_DIRNAME = "scratch"


def clean_path_arg(raw: object) -> str:
    return str(raw or "").strip().strip("\"'")


def _diag_path(path: object) -> str:
    try:
        return json.dumps(str(path), ensure_ascii=True)
    except (TypeError, ValueError):
        return "\"<unprintable-path>\""


def _run_capture(argv: list[str], timeout: int = 15) -> str | None:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _sample_windows() -> dict:
    sample: dict = {"cpu_percent": None, "mem_percent": None,
                    "disk_percent": None, "temp_c": None,
                    "temp_source": "unavailable", "os": "windows"}
    out = _run_capture(["wmic", "cpu", "get", "loadpercentage", "/value"])
    if out:
        for line in out.splitlines():
            line = line.strip()
            if line.lower().startswith("loadpercentage="):
                try:
                    sample["cpu_percent"] = float(line.split("=", 1)[1])
                except ValueError:
                    pass
    out = _run_capture(["wmic", "OS", "get",
                        "FreePhysicalMemory,TotalVisibleMemorySize", "/value"])
    if out:
        vals = {}
        for line in out.splitlines():
            if "=" in line:
                k, v = line.strip().split("=", 1)
                vals[k.strip().lower()] = v.strip()
        try:
            free = float(vals["freephysicalmemory"])
            total = float(vals["totalvisiblememorysize"])
            if total > 0:
                sample["mem_percent"] = round(100.0 * (1.0 - free / total), 1)
        except (KeyError, ValueError):
            pass
    out = _run_capture(["wmic", "logicaldisk", "where", "DriveType=3",
                        "get", "DeviceID,FreeSpace,Size", "/value"])
    worst = None
    if out:
        cur: dict = {}
        for line in out.splitlines() + [""]:
            line = line.strip()
            if not line:
                try:
                    free = float(cur["freespace"])
                    size = float(cur["size"])
                    if size > 0:
                        pct = 100.0 * (1.0 - free / size)
                        worst = pct if worst is None else max(worst, pct)
                except (KeyError, ValueError):
                    pass
                cur = {}
            elif "=" in line:
                k, v = line.split("=", 1)
                cur[k.strip().lower()] = v.strip()
    sample["disk_percent"] = None if worst is None else round(worst, 1)
    out = _run_capture(["wmic", "/namespace:\\\\root\\wmi", "path",
                        "MSAcpi_ThermalZoneTemperature", "get",
                        "CurrentTemperature", "/value"])
    if out:
        for line in out.splitlines():
            line = line.strip()
            if line.lower().startswith("currenttemperature="):
                try:
                    deci_k = float(line.split("=", 1)[1])
                    sample["temp_c"] = round(deci_k / 10.0 - 273.15, 1)
                    sample["temp_source"] = "wmi_thermal_zone"
                except ValueError:
                    pass
                break
    return sample


def _sample_linux() -> dict:
    sample: dict = {"cpu_percent": None, "mem_percent": None,
                    "disk_percent": None, "temp_c": None,
                    "temp_source": "unavailable", "os": "linux"}

    def _cpu_times() -> tuple[int, int] | None:
        try:
            parts = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
            nums = [int(p) for p in parts]
            return sum(nums), nums[3] + (nums[4] if len(nums) > 4 else 0)
        except (OSError, ValueError, IndexError):
            return None

    first = _cpu_times()
    if first is not None:
        time.sleep(1)
        second = _cpu_times()
        if second is not None and second[0] > first[0]:
            busy = (second[0] - second[1]) - (first[0] - first[1])
            sample["cpu_percent"] = round(100.0 * busy / (second[0] - first[0]), 1)
    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                mem[k.strip()] = v.strip().split()[0]
        total = float(mem["MemTotal"])
        avail = float(mem.get("MemAvailable", mem.get("MemFree", 0)))
        if total > 0:
            sample["mem_percent"] = round(100.0 * (1.0 - avail / total), 1)
    except (OSError, ValueError, KeyError, IndexError):
        pass
    try:
        usage = shutil.disk_usage(str(Path.home()))
        if usage.total > 0:
            sample["disk_percent"] = round(100.0 * usage.used / usage.total, 1)
    except OSError:
        pass
    try:
        thermal = Path("/sys/class/thermal")
        if thermal.is_dir():
            for zone in sorted(thermal.iterdir()):
                temp_file = zone / "temp"
                try:
                    if temp_file.is_file():
                        raw = int(temp_file.read_text().strip())
                        if raw > 0:
                            sample["temp_c"] = round(raw / 1000.0, 1)
                            sample["temp_source"] = f"sysfs:{zone.name}"
                            break
                except (OSError, ValueError):
                    continue
    except OSError:
        pass
    return sample


def _sample_generic() -> dict:
    sample: dict = {"cpu_percent": None, "mem_percent": None,
                    "disk_percent": None, "temp_c": None,
                    "temp_source": "unavailable", "os": sys.platform}
    try:
        usage = shutil.disk_usage(str(Path.home()))
        if usage.total > 0:
            sample["disk_percent"] = round(100.0 * usage.used / usage.total, 1)
    except OSError:
        pass
    return sample


def parse_wmic_process_list(text: str) -> list[tuple[str, int]]:
    """Parse ``wmic process get Name,WorkingSetSize /value`` output.

    Returns [(process_name, working_set_bytes)] in listed order, skipping
    unnamed or zero-byte entries. Pure function — canned-testable.
    """
    out: list[tuple[str, int]] = []
    cur: dict[str, str] = {}

    def _flush() -> None:
        name = (cur.get("name") or "").strip()
        try:
            ws = int((cur.get("workingsetsize") or "0").strip())
        except ValueError:
            ws = 0
        if name and ws > 0:
            out.append((name[:128], ws))
        cur.clear()

    for line in (text or "").splitlines() + [""]:
        stripped = line.strip()
        if not stripped:
            if cur:
                _flush()
            continue
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            cur[key.strip().lower()] = value.strip()
    return out


def _top_processes_windows(limit: int = 5) -> list[dict]:
    out = _run_capture(["wmic", "process", "get", "Name,WorkingSetSize", "/value"])
    if not out:
        return []
    totals: dict[str, int] = {}
    for name, ws in parse_wmic_process_list(out):
        totals[name] = totals.get(name, 0) + ws
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:limit]
    return [{"name": name, "working_set_mb": round(ws / (1024 * 1024), 1)}
            for name, ws in ranked]


def _top_processes_linux(limit: int = 5) -> list[dict]:
    totals: dict[str, int] = {}
    try:
        proc = Path("/proc")
        if not proc.is_dir():
            return []
        for pid_dir in proc.iterdir():
            if not pid_dir.name.isdigit():
                continue
            try:
                if (pid_dir / "status").is_symlink():
                    continue
                name = ""
                rss_kb = 0
                for line in (pid_dir / "status").read_text().splitlines():
                    if line.startswith("Name:"):
                        name = line.split(":", 1)[1].strip()[:128]
                    elif line.startswith("VmRSS:"):
                        rss_kb = int(line.split(":", 1)[1].strip().split()[0])
                if name and rss_kb > 0:
                    totals[name] = totals.get(name, 0) + rss_kb * 1024
            except (OSError, ValueError, IndexError):
                continue
    except OSError:
        return []
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:limit]
    return [{"name": name, "working_set_mb": round(ws / (1024 * 1024), 1)}
            for name, ws in ranked]


def top_processes_by_memory(limit: int = 5) -> list[dict]:
    """Top RAM consumers as [{name, working_set_mb}], most hungry first.

    Names only — no PIDs, no paths, no command lines (nothing sensitive).
    Empty list when the OS exposes nothing. Never raises.
    """
    try:
        if sys.platform == "win32":
            return _top_processes_windows(limit)
        if sys.platform.startswith("linux"):
            return _top_processes_linux(limit)
    except Exception:  # noqa: BLE001 - triage must never break the guard
        pass
    return []


def apply_memory_relief(mem_before: object) -> dict:
    """Safe, self-only memory relief. NEVER kills, NEVER touches other processes.

    1. ``gc.collect()`` on our own interpreter (frees our own garbage only).
    2. Windows only: ``EmptyWorkingSet`` on OUR OWN process handle — asks
       Windows to trim OUR working set. User apps are never enumerated for
       action, never signalled, never suspended.
    3. Re-samples mem % so the report shows an honest before/after.

    Never raises; every field says what actually happened.
    """
    collected = 0
    try:
        collected = int(gc.collect())
    except Exception:  # noqa: BLE001 - relief is best effort
        collected = 0
    trimmed = False
    trim_source = "not_attempted"
    if sys.platform == "win32":
        trim_source = "empty_working_set_self_only"
        try:
            import ctypes  # noqa: PLC0415 - windows-only, loaded lazily

            current = ctypes.windll.kernel32.GetCurrentProcess()
            trimmed = bool(ctypes.windll.psapi.EmptyWorkingSet(current))
        except Exception:  # noqa: BLE001 - relief is best effort
            trimmed = False
    else:
        trim_source = "unsupported_platform_gc_only"
    mem_after: object = None
    try:
        mem_after = sample().get("mem_percent")
    except Exception:  # noqa: BLE001 - re-sample is best effort
        mem_after = None
    return {
        "attempted": True,
        "gc_collected": collected,
        "working_set_trimmed": trimmed,
        "trim_source": trim_source,
        "mem_before": mem_before,
        "mem_after": mem_after,
        "killed_processes": 0,
        "touched_other_processes": False,
    }


def parse_wmic_pagefile(text: str) -> list[dict]:
    """Parse ``wmic pagefile get Name,CurrentUsage,PeakUsage /value`` blocks.

    Returns [{name, used_mb, peak_mb}] (wmic reports MB). Missing counters
    become None; unnamed entries are skipped. Pure — canned-testable.
    """
    out: list[dict] = []
    cur: dict[str, str] = {}

    def _flush() -> None:
        name = (cur.get("name") or "").strip()
        if not name:
            cur.clear()
            return
        def _num(key: str) -> int | None:
            try:
                return int((cur.get(key) or "").strip())
            except ValueError:
                return None
        out.append({"name": name[:128], "used_mb": _num("currentusage"),
                    "peak_mb": _num("peakusage")})
        cur.clear()

    for line in (text or "").splitlines() + [""]:
        stripped = line.strip()
        if not stripped:
            if cur:
                _flush()
            continue
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            cur[key.strip().lower()] = value.strip()
    return out


def _sample_pagefile() -> dict:
    """Virtual-RAM health, read-only. Never raises, never changes the system."""
    try:
        if sys.platform == "win32":
            out = _run_capture(["wmic", "pagefile", "get",
                                "Name,CurrentUsage,PeakUsage", "/value"])
            files = parse_wmic_pagefile(out or "")
            used = sum(f["used_mb"] for f in files if isinstance(f["used_mb"], int))
            return {"present": bool(files), "source": "wmic_pagefile",
                    "files": files, "used_mb_total": used if files else None}
        if sys.platform.startswith("linux"):
            try:
                total_kb, free_kb = 0, 0
                for line in Path("/proc/meminfo").read_text().splitlines():
                    if line.startswith("SwapTotal:"):
                        total_kb = int(line.split(":", 1)[1].strip().split()[0])
                    elif line.startswith("SwapFree:"):
                        free_kb = int(line.split(":", 1)[1].strip().split()[0])
                total_mb = round(total_kb / 1024.0, 1)
                return {"present": total_kb > 0, "source": "linux_swap",
                        "files": [], "total_mb": total_mb,
                        "used_mb_total": round((total_kb - free_kb) / 1024.0, 1)}
            except (OSError, ValueError, IndexError):
                pass
    except Exception:  # noqa: BLE001 - pagefile probe never breaks sampling
        pass
    return {"present": False, "source": "unavailable", "files": [],
            "used_mb_total": None}


def parse_battery_wmic(text: str) -> dict:
    """Parse ``wmic Path Win32_Battery get BatteryStatus,EstimatedChargeRemaining``.

    BatteryStatus 1=discharging, 2=AC+mains. Pure function, canned-testable.
    """
    status, charge = None, None
    for line in (text or "").splitlines():
        low = line.strip().lower()
        if low.startswith("batterystatus="):
            try:
                status = int(low.split("=", 1)[1])
            except ValueError:
                pass
        elif low.startswith("estimatedchargeremaining="):
            try:
                charge = float(low.split("=", 1)[1])
            except ValueError:
                pass
    if status is None and charge is None:
        return {"source": "unknown", "battery_percent": None,
                "power_source": "wmic_battery_absent_or_unreadable"}
    source = "battery" if status == 1 else ("ac" if status == 2 else "unknown")
    return {"source": source, "battery_percent": charge,
            "power_source": "wmic_win32_battery"}


def _sample_power() -> dict:
    if sys.platform == "win32":
        out = _run_capture(["wmic", "Path", "Win32_Battery", "get",
                            "BatteryStatus,EstimatedChargeRemaining", "/value"])
        if out is None:
            return {"source": "unknown", "battery_percent": None,
                    "power_source": "wmic_unavailable"}
        return parse_battery_wmic(out)
    if sys.platform.startswith("linux"):
        try:
            base = Path("/sys/class/power_supply")
            if base.is_dir():
                for node in sorted(base.iterdir()):
                    if node.is_symlink():
                        continue
                    try:
                        kind = (node / "type").read_text().strip().lower()
                    except OSError:
                        continue
                    if kind not in ("battery", "mains", "usb"):
                        continue
                    try:
                        scope = (node / "scope").read_text().strip().lower()
                        if scope == "device":
                            continue
                    except OSError:
                        pass
                    if kind == "battery":
                        pct = None
                        try:
                            pct = float((node / "capacity").read_text().strip())
                        except (OSError, ValueError):
                            pass
                        try:
                            st = (node / "status").read_text().strip().lower()
                        except OSError:
                            st = "unknown"
                        src = "battery" if st == "discharging" else (
                            "ac" if st in ("charging", "full") else "unknown")
                        return {"source": src, "battery_percent": pct,
                                "power_source": f"sysfs:{node.name}"}
        except OSError:
            pass
    return {"source": "unknown", "battery_percent": None,
            "power_source": "unavailable"}


def sample() -> dict:
    if sys.platform == "win32":
        reading = _sample_windows()
    elif sys.platform.startswith("linux"):
        reading = _sample_linux()
    else:
        reading = _sample_generic()
    reading["power"] = _sample_power()
    reading["pagefile"] = _sample_pagefile()
    return reading


def classify(sample: dict) -> tuple[str, list[str]]:
    """Map one sample to (level, reasons). Pure function — unit-testable."""
    reasons: list[str] = []
    level = "normal"

    def _check(value: object, warn: float, crit: float, label: str) -> None:
        nonlocal level
        if not isinstance(value, (int, float)):
            return
        if value >= crit:
            level = "critical"
            reasons.append(f"{label}_critical:{value}")
        elif value >= warn and level != "critical":
            level = "throttled"
            reasons.append(f"{label}_high:{value}")

    _check(sample.get("cpu_percent"), CPU_WARN, CPU_CRIT, "cpu")
    _check(sample.get("mem_percent"), MEM_WARN, MEM_CRIT, "mem")
    _check(sample.get("disk_percent"), DISK_WARN, DISK_CRIT, "disk")
    _check(sample.get("temp_c"), TEMP_WARN_C, TEMP_CRIT_C, "temp")
    power = sample.get("power")
    if isinstance(power, dict) and power.get("source") == "battery":
        pct = power.get("battery_percent")
        if isinstance(pct, (int, float)) and pct <= BATTERY_LOW_PCT and level == "normal":
            level = "throttled"
            reasons.append(f"battery_low:{pct}")
    return level, reasons


def enforce_scratch_hygiene(runtime: Path, cap_bytes: int = HYGIENE_CAP_BYTES) -> dict:
    """Cap kit-owned runtime/scratch/ at 128 MB, oldest files first.

    Only regular files strictly inside the scratch dir are ever removed;
    symlinks are never followed and never deleted. Returns counts only.
    Never raises.
    """
    result: dict = {"dir": HYGIENE_DIRNAME, "cap_bytes": cap_bytes,
                    "bytes_before": 0, "bytes_after": 0, "files_seen": 0,
                    "removed_files": 0, "removed_bytes": 0, "state": "absent"}
    try:
        scratch = runtime / HYGIENE_DIRNAME
        if scratch.is_symlink() or not scratch.is_dir():
            return result
        result["state"] = "ok"
        entries: list[tuple[float, int, Path]] = []
        for entry in scratch.rglob("*"):
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                # Belt and braces: the file must really live under scratch/.
                entry.relative_to(scratch)
                st = entry.stat()
                entries.append((st.st_mtime, st.st_size, entry))
            except (OSError, ValueError):
                continue
        result["files_seen"] = len(entries)
        total = sum(size for _, size, _ in entries)
        result["bytes_before"] = total
        result["bytes_after"] = total
        if total <= cap_bytes:
            return result
        entries.sort(key=lambda e: (e[0], str(e[2])))
        for _mtime, size, entry in entries:
            if total <= cap_bytes:
                break
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                entry.unlink()
            except OSError:
                continue
            total -= size
            result["removed_files"] += 1
            result["removed_bytes"] += size
        result["bytes_after"] = total
        result["state"] = "enforced" if total <= cap_bytes else "over_cap_unremovable"
        return result
    except OSError:
        result["state"] = "unreadable"
        return result


def _read_prev(runtime: Path) -> dict | None:
    path = runtime / REPORT_NAME
    try:
        if path.is_symlink() or not path.is_file():
            return None
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def _prev_fresh(prev: dict | None) -> bool:
    if not prev:
        return False
    try:
        stamp = datetime.fromisoformat(str(prev.get("sampled_utc")))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        return 0 <= age <= CONFIRM_SECONDS
    except (ValueError, TypeError):
        return False


def _audit_event(scripts_dir: Path, runtime: Path, kind: str, detail: str) -> None:
    """Best-effort audit receipt. Never raises, never blocks the guard."""
    try:
        if "" in sys.path:
            pass
        sys.path.insert(0, str(scripts_dir))
        try:
            import audit_receipts
            audit_receipts.append_entry(runtime / audit_receipts.LEDGER_NAME,
                                        kind, detail[:200])
        finally:
            try:
                sys.path.remove(str(scripts_dir))
            except ValueError:
                pass
    except Exception:  # noqa: BLE001 - audit must never break the guard
        pass


def build_report(runtime: Path, scripts_dir: Path) -> dict:
    now = datetime.now(timezone.utc)
    reading = sample()
    reading["top_processes"] = top_processes_by_memory(5)
    level, reasons = classify(reading)
    prev = _read_prev(runtime)
    prev_state = (prev or {}).get("state")

    # Confirmation: a lone hot sample only watches; a fresh agreeing previous
    # report (or flag already set) confirms. Critical heat skips confirmation.
    flag_path = runtime / THROTTLE_FLAG
    flag_present = flag_path.is_file() or flag_path.is_symlink()
    if level == "critical":
        state = "critical"
    elif level == "throttled" and (_prev_fresh(prev) and prev_state in ("throttled", "critical")
                                  or flag_present):
        state = "throttled"
    elif level == "throttled":
        state = "watching"
    else:
        state = "normal"

    hygiene = enforce_scratch_hygiene(runtime)
    pagefile = reading.get("pagefile") if isinstance(reading.get("pagefile"), dict) else {}
    pagefile_note = None
    mem_for_note = reading.get("mem_percent")
    if (isinstance(mem_for_note, (int, float)) and mem_for_note >= MEM_WARN
            and not pagefile.get("present")):
        pagefile_note = "virtual_ram_absent_on_low_ram"
    mem_now = reading.get("mem_percent")
    if isinstance(mem_now, (int, float)) and mem_now >= MEM_WARN:
        relief = apply_memory_relief(mem_now)
    else:
        relief = {
            "attempted": False,
            "gc_collected": 0,
            "working_set_trimmed": False,
            "trim_source": "below_warn_line",
            "mem_before": mem_now,
            "mem_after": mem_now,
            "killed_processes": 0,
            "touched_other_processes": False,
        }
    report = {
        "schema": SCHEMA,
        "sampled_utc": now.replace(microsecond=0).isoformat(),
        "state": state,
        "instant_level": level,
        "reasons": reasons,
        "sample": reading,
        "hygiene": hygiene,
        "memory_relief": relief,
        "pagefile_note": pagefile_note,
        "thresholds": {
            "cpu_warn": CPU_WARN, "cpu_crit": CPU_CRIT,
            "mem_warn": MEM_WARN, "mem_crit": MEM_CRIT,
            "disk_warn": DISK_WARN, "disk_crit": DISK_CRIT,
            "temp_warn_c": TEMP_WARN_C, "temp_crit_c": TEMP_CRIT_C,
        },
        "throttle_flag": flag_present,
        "network_calls": 0,
        "publish_authorized": False,
        "uploads_performed": 0,
        "zero_mix": True,
    }

    # Maintain the control flag + audit transitions.
    want_flag = state in ("throttled", "critical")
    transition = None
    try:
        if want_flag and not flag_present:
            flag_path.write_text(
                f"THROTTLED {now.replace(microsecond=0).isoformat()} "
                f"state={state} reasons={','.join(reasons) or 'none'}\n",
                encoding="utf-8")
            transition = ("thermal_throttle_on", f"{state}:{','.join(reasons)[:150]}")
        elif not want_flag and flag_path.is_file() and not flag_path.is_symlink():
            flag_path.unlink()
            transition = ("thermal_throttle_off", f"back_to_{state}")
    except OSError:
        report["flag_error"] = True
    if transition and prev_state != state:
        _audit_event(scripts_dir, runtime, transition[0], transition[1])
        report["audited_transition"] = transition[0]
    report["throttle_flag"] = flag_path.is_file()
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    here = Path(__file__).resolve()
    default_kit = here.parents[2]
    ap = argparse.ArgumentParser(description="Thermal & resource guard (report + throttle flag).")
    ap.add_argument("--kit-root", default=str(default_kit), help="Kit root folder")
    ap.add_argument("--runtime", default="runtime", help="Runtime folder")
    ap.add_argument("--out", default=None, help="Output path (default <runtime>/thermal-guard.json)")
    ap.add_argument("--once", action="store_true", help="Take one sample and exit")
    args = ap.parse_args(argv)

    kit_root = Path(clean_path_arg(args.kit_root)).expanduser()
    runtime = Path(clean_path_arg(args.runtime)).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    out = (Path(clean_path_arg(args.out)).expanduser() if args.out else runtime / REPORT_NAME)

    report = build_report(runtime, kit_root / "app" / "scripts")
    try:
        runtime.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f".{out.name}.tmp")
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(out)
    except OSError as exc:
        print(f"THERMAL_GUARD_WRITE_FAILED err={type(exc).__name__}", flush=True)
        return 1

    s = report["sample"]
    tops = s.get("top_processes") or []
    top1 = f"{tops[0]['name']}:{tops[0]['working_set_mb']}MB" if tops else "none"
    relief = report.get("memory_relief") or {}
    pf = s.get("pagefile") or {}
    print(f"THERMAL_GUARD_OK state={report['state']} cpu={s.get('cpu_percent')} "
          f"mem={s.get('mem_percent')} disk={s.get('disk_percent')} temp_c={s.get('temp_c')} "
          f"top1={top1} relief={relief.get('mem_before')}->{relief.get('mem_after')} "
          f"pagefile={pf.get('present')}:{pf.get('used_mb_total')} "
          f"flag={report['throttle_flag']} network_calls=0 path={_diag_path(out)}", flush=True)
    return 0




CRASH_LOG_NAME = "thermal-guard-crash.log"
CRASH_SCHEMA = "KHATTRI_SIDECAR_CRASH_V1"


def _crash_runtime_dir(argv=None):
    """Best-effort runtime dir from --runtime (default: ./runtime)."""
    args = list(sys.argv[1:] if argv is None else argv)
    for i, arg in enumerate(args):
        if arg == "--runtime" and i + 1 < len(args):
            try:
                return Path(args[i + 1]).expanduser()
            except Exception:
                break
    return Path("runtime")


def _write_crash_log(crash_name, exc, argv=None):
    """One-line crash receipt. Never raises, never prints secrets."""
    try:
        args = [str(a) for a in (sys.argv[1:] if argv is None else argv)][-4:]
        payload = {
            "schema": CRASH_SCHEMA,
            "sidecar": crash_name,
            "utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "error_type": type(exc).__name__,
            "argv_tail": args,
        }
        runtime_dir = _crash_runtime_dir(argv)
        runtime_dir.mkdir(parents=True, exist_ok=True)
        tmp = runtime_dir / (crash_name + ".tmp")
        tmp.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(runtime_dir / crash_name)
    except Exception:
        pass


def _guarded_main(argv=None, _main=None):
    """Run main(); any escaping death becomes a crash receipt, never silence."""
    target = _main if _main is not None else main
    try:
        return target() if argv is None else target(argv)
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException as exc:  # noqa: BLE001 - death must leave a receipt
        print(f"THERMAL_GUARD_CRASHED err={type(exc).__name__}", flush=True)
        _write_crash_log(CRASH_LOG_NAME, exc, argv)
        return 1

if __name__ == "__main__":
    raise SystemExit(_guarded_main())
