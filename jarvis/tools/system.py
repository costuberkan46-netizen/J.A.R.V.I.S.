"""Systeminformationen: CPU, RAM, Datenträger, Prozesse, Netzwerk, Zeit."""

from __future__ import annotations

import asyncio
import datetime as dt
import platform
import socket
import time
from typing import Any

import psutil

from ..security import Level
from .base import ToolContext, ToolRegistry, ToolResult, schema

GB = 1024 ** 3


def _round(x: float, n: int = 1) -> float:
    return round(float(x), n)


def snapshot(include_processes: bool = True) -> dict[str, Any]:
    """Echte Messwerte. Felder, die das Betriebssystem nicht liefert, werden als None ausgewiesen."""
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or part.fstype == "" or part.mountpoint.startswith(("/snap", "/boot/efi")):
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        if u.total < GB:  # virtuelle Mini-Dateisysteme ausblenden
            continue
        disks.append({"mount": part.mountpoint, "fs": part.fstype, "total_gb": _round(u.total / GB),
                      "free_gb": _round(u.free / GB), "used_percent": _round(u.percent)})
    freq = psutil.cpu_freq()
    temps: dict[str, Any] | None = None
    if hasattr(psutil, "sensors_temperatures"):
        try:
            raw = psutil.sensors_temperatures()
            temps = {k: [_round(e.current) for e in v] for k, v in raw.items()} or None
        except Exception:
            temps = None
    battery = None
    try:
        b = psutil.sensors_battery()
        if b:
            battery = {"percent": _round(b.percent), "plugged_in": b.power_plugged}
    except Exception:
        pass
    data: dict[str, Any] = {
        "os": f"{platform.system()} {platform.release()}",
        "host": platform.node(),
        "uptime_h": _round((time.time() - psutil.boot_time()) / 3600),
        "cpu": {"percent": psutil.cpu_percent(interval=None), "per_core": psutil.cpu_percent(interval=None, percpu=True),
                "cores_logical": psutil.cpu_count(), "cores_physical": psutil.cpu_count(logical=False),
                "freq_mhz": _round(freq.current, 0) if freq else None},
        "memory": {"total_gb": _round(vm.total / GB), "used_gb": _round((vm.total - vm.available) / GB),
                   "percent": _round(vm.percent), "swap_percent": _round(sw.percent)},
        "disks": disks,
        "temperatures_c": temps,
        "battery": battery,
        "gpu": None,  # GPU-Telemetrie (AMD) folgt in Phase 3 über LibreHardwareMonitor
    }
    if include_processes:
        data["top_processes"] = top_processes("cpu", 5)
    return data


def top_processes(sort_by: str = "cpu", limit: int = 10) -> list[dict[str, Any]]:
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        try:
            info = p.info
            procs.append({"pid": info["pid"], "name": info["name"], "cpu_percent": info["cpu_percent"] or 0.0,
                          "memory_mb": _round((info["memory_info"].rss if info["memory_info"] else 0) / 1024 ** 2)})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    key = "memory_mb" if sort_by.startswith("mem") else "cpu_percent"
    return sorted(procs, key=lambda d: d[key], reverse=True)[:limit]


async def internet_check(timeout: float = 2.0) -> dict[str, Any]:
    async def tcp(host: str, port: int) -> float | None:
        t0 = time.perf_counter()
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
            w.close()
            return _round((time.perf_counter() - t0) * 1000)
        except Exception:
            return None

    async def dns() -> bool:
        try:
            await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo("example.com", 443), timeout)
            return True
        except Exception:
            return False

    ip_ms, dns_ok = await asyncio.gather(tcp("1.1.1.1", 443), dns())
    return {"online": ip_ms is not None, "latency_ms": ip_ms, "dns_ok": dns_ok}


def _prime_cpu() -> None:
    # psutil liefert beim ersten Aufruf 0.0 – einmal vorab initialisieren.
    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)
    for p in psutil.process_iter(["cpu_percent"]):
        pass


def register(reg: ToolRegistry) -> None:
    _prime_cpu()

    @reg.tool("system_status", "Aktuelle Messwerte des Computers: CPU, RAM, Datenträger, Temperaturen "
              "(falls vom System geliefert), Akku, Laufzeit und die Prozesse mit der höchsten CPU-Last.",
              schema(), Level.READ, category="system")
    async def system_status(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        await asyncio.sleep(0.3)  # kurzes Messfenster für sinnvolle CPU-Werte
        return ToolResult(True, snapshot())

    @reg.tool("list_processes", "Laufende Prozesse, sortiert nach CPU oder Arbeitsspeicher.",
              schema(sort_by={"type": "string", "enum": ["cpu", "memory"]},
                     limit={"type": "integer", "description": "Anzahl, Standard 10"}),
              Level.READ, category="system")
    async def list_processes(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        await asyncio.sleep(0.3)
        return ToolResult(True, top_processes(args.get("sort_by", "cpu"), min(50, int(args.get("limit", 10)))))

    @reg.tool("network_status", "Prüft Internetverbindung, DNS und Latenz und listet aktive Netzwerkadapter.",
              schema(), Level.READ, category="system")
    async def network_status(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        adapters = []
        for name, st in stats.items():
            if not st.isup or name.lower().startswith(("lo", "loopback")):
                continue
            ipv4 = [a.address for a in addrs.get(name, []) if a.family == socket.AF_INET]
            adapters.append({"name": name, "speed_mbit": st.speed or None, "ipv4": ipv4})
        return ToolResult(True, {"internet": await internet_check(), "adapters": adapters})

    @reg.tool("get_datetime", "Aktuelles Datum, Uhrzeit, Wochentag und Zeitzone.", schema(), Level.READ,
              category="system")
    async def get_datetime(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        now = dt.datetime.now().astimezone()
        days = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
        return ToolResult(True, {"iso": now.isoformat(timespec="seconds"), "weekday": days[now.weekday()],
                                 "timezone": str(now.tzinfo)})
