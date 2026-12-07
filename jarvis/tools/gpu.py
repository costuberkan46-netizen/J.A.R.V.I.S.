"""GPU-Telemetrie unter Windows über die Leistungsindikatoren des Grafiktreibers (WDDM).

Funktioniert herstellerunabhängig (AMD, NVIDIA, Intel) ohne Zusatzsoftware: Auslastung je
Engine-Typ (3D, Compute, Video …) und belegter Grafikspeicher. Verwendet werden die WMI-Klassen
Win32_PerfFormattedData_GPUPerformanceCounters_*, deren Namen – anders als die Get-Counter-Pfade –
auf deutschem Windows nicht übersetzt sind.

Temperaturen liefert Windows auf diesem Weg nicht; dafür ist später LibreHardwareMonitor vorgesehen.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import threading
import time
from typing import Any

PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$r = @{}
try { $r.name = (Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notmatch 'Basic|Remote|Virtual|Meta' } | Select-Object -First 1).Name } catch {}
try {
  $g = @{}
  foreach ($x in Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine) {
    if ($x.Name -match 'engtype_(.+)$') { $t = $Matches[1]; $g[$t] = [double]$g[$t] + [double]$x.UtilizationPercentage }
  }
  $r.engines = $g
} catch {}
try { $r.vram_used_bytes = (Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory | Measure-Object DedicatedUsage -Maximum).Maximum } catch {}
try {
  $p = Get-ItemProperty 'HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*' -ErrorAction SilentlyContinue |
       Where-Object { $_.'HardwareInformation.qwMemorySize' } | Select-Object -First 1
  if ($p) { $r.vram_total_bytes = $p.'HardwareInformation.qwMemorySize' }
} catch {}
$r | ConvertTo-Json -Compress -Depth 3
"""

GB = 1024 ** 3
_lock = threading.Lock()
_cache: dict[str, Any] = {"ts": 0.0, "data": None}


def _as_int(v: Any) -> int | None:
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, list) and all(isinstance(b, int) for b in v):  # REG_BINARY
        return int.from_bytes(bytes(v), "little")
    return None


def parse(raw: str) -> dict[str, Any] | None:
    """Wandelt die JSON-Ausgabe des PowerShell-Skripts in ein kompaktes Ergebnis um."""
    try:
        d = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(d, dict):
        return None
    per_type: dict[str, float] = {}
    for name, val in (d.get("engines") or {}).items():
        base = re.sub(r"[_ ]?\d+$", "", str(name)).strip() or str(name)
        per_type[base] = per_type.get(base, 0.0) + float(val or 0)
    per_type = {k: round(min(100.0, v), 1) for k, v in per_type.items()}
    busiest = max(per_type, key=per_type.get) if per_type else None
    used, total = _as_int(d.get("vram_used_bytes")), _as_int(d.get("vram_total_bytes"))
    if not d.get("name") and not per_type and used is None:
        return None
    return {
        "name": d.get("name"),
        "utilization_percent": per_type.get(busiest) if busiest else None,
        "busiest_engine": busiest,
        "engines_percent": per_type or None,
        "vram_used_gb": round(used / GB, 1) if used is not None else None,
        "vram_total_gb": round(total / GB, 1) if total else None,
        "temperature_c": None,
    }


def _query() -> dict[str, Any] | None:
    enc = base64.b64encode(PS_SCRIPT.encode("utf-16-le")).decode()
    # stderr verwerfen: PowerShell 5.1 schreibt dort Fortschrittsmeldungen als CLIXML in der OEM-Codepage
    # („Module werden für erstmalige Verwendung vorbereitet“) – deren Dekodierung ließ die Abfrage scheitern.
    out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return parse(out.stdout.decode("utf-8", errors="replace").strip())


def gpu_info(max_age_s: float = 8.0) -> dict[str, Any] | None:
    """Aktuelle GPU-Werte (zwischengespeichert). None, wenn nicht verfügbar (z. B. kein Windows)."""
    if sys.platform != "win32":
        return None
    now = time.monotonic()
    if now - _cache["ts"] < max_age_s:
        return _cache["data"]
    if not _lock.acquire(blocking=False):  # läuft schon eine Abfrage -> alten Wert liefern
        return _cache["data"]
    try:
        try:
            data = _query()
        except Exception:
            data = None
        _cache.update(ts=time.monotonic(), data=data)
        return data
    finally:
        _lock.release()
