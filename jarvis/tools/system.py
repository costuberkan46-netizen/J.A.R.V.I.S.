"""Systeminformationen: CPU, RAM, Datenträger, Prozesse, Netzwerk, Zeit."""

from __future__ import annotations

import asyncio
import datetime as dt
import locale
import platform
import socket
import time
from typing import Any

import psutil

from ..security import Level
from .base import ToolContext, ToolRegistry, ToolResult, schema


def tz_name(now: dt.datetime) -> str:
    """Name der Zeitzone, auch wenn eine Bibliothek die C-Locale verstellt hat (Windows liefert den Namen
    dann als falsch dekodierte ANSI-Bytes, z. B. „Mitteleurop\\udce4ische Zeit“)."""
    name = now.tzname() or ""
    if any("\udc80" <= ch <= "\udcff" for ch in name):
        try:
            name = name.encode("utf-8", "surrogateescape").decode(locale.getencoding(), "replace")
        except (LookupError, UnicodeError):
            name = ""
    if not name:
        off = now.utcoffset() or dt.timedelta(0)
        mins = int(off.total_seconds() // 60)
        name = f"UTC{'+' if mins >= 0 else '-'}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}"
    return name


GB = 1024 ** 3


def _round(x: float, n: int = 1) -> float:
    return round(float(x), n)


IDLE_NAMES = {"system idle process", "idle"}


def snapshot(include_processes: bool = True, gpu_max_age_s: float = 8.0) -> dict[str, Any]:
    """Echte Messwerte. Felder, die das Betriebssystem nicht liefert, werden als None ausgewiesen.

    Die Schlüssel sind bewusst eindeutig benannt (z. B. uptime_since_boot_h statt uptime), weil
    Sprachmodelle mehrdeutige Felder sonst falsch deuten. `findings` steht vorn und enthält
    bereits ausgewertete Auffälligkeiten.
    """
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
    from .gpu import gpu_info

    data: dict[str, Any] = {
        "findings": [],
        "os": f"{platform.system()} {platform.release()}",
        "host": platform.node(),
        "uptime_since_boot_h": _round((time.time() - psutil.boot_time()) / 3600),
        "cpu": {"usage_percent": psutil.cpu_percent(interval=None),
                "per_core_percent": psutil.cpu_percent(interval=None, percpu=True),
                "cores_logical": psutil.cpu_count(), "cores_physical": psutil.cpu_count(logical=False),
                "freq_mhz": _round(freq.current, 0) if freq else None},
        "memory": {"total_gb": _round(vm.total / GB), "used_gb": _round((vm.total - vm.available) / GB),
                   "usage_percent": _round(vm.percent), "swap_usage_percent": _round(sw.percent)},
        "disks": disks,
        "gpu": gpu_info(gpu_max_age_s),
        "temperatures_c": temps,
        "battery": battery,
    }
    if include_processes:
        data["top_processes"] = top_processes("cpu", 5)
    data["findings"] = analyze(data)
    return data


def analyze(d: dict[str, Any]) -> list[dict[str, str]]:
    """Bewertet Messwerte nach festen Schwellen. Ergebnis: Liste mit severity high/medium."""
    out: list[dict[str, str]] = []

    def add(sev: str, text: str) -> None:
        out.append({"severity": sev, "text": text})

    for disk in d.get("disks", []):
        free, used, total = disk["free_gb"], disk["used_percent"], disk["total_gb"]
        if used >= 95 or (free < 20 and total >= 100):
            add("high", f"Laufwerk {disk['mount']} ist fast voll: nur {free} GB frei ({used:.0f} % belegt).")
        elif used >= 90:
            add("medium", f"Laufwerk {disk['mount']} wird knapp: {free} GB frei ({used:.0f} % belegt).")
    mem = d.get("memory", {}).get("usage_percent", 0)
    if mem >= 90:
        add("high", f"Arbeitsspeicher fast voll ({mem:.0f} %).")
    elif mem >= 80:
        add("medium", f"Arbeitsspeicher stark belegt ({mem:.0f} %).")
    cpu = d.get("cpu", {}).get("usage_percent", 0)
    if cpu >= 90:
        add("medium", f"Prozessor nahezu voll ausgelastet ({cpu:.0f} %).")
    for sensor, vals in (d.get("temperatures_c") or {}).items():
        hottest = max(vals) if vals else 0
        if hottest >= 90:
            add("high", f"Temperatur {sensor} kritisch: {hottest} °C.")
        elif hottest >= 80:
            add("medium", f"Temperatur {sensor} hoch: {hottest} °C.")
    bat = d.get("battery")
    if bat and not bat["plugged_in"] and bat["percent"] < 15:
        add("high", f"Akku fast leer ({bat['percent']:.0f} %).")
    gpu = d.get("gpu") or {}
    if gpu.get("vram_used_gb") and gpu.get("vram_total_gb") and gpu["vram_used_gb"] / gpu["vram_total_gb"] >= 0.95:
        add("medium", f"Grafikspeicher fast voll ({gpu['vram_used_gb']} von {gpu['vram_total_gb']} GB).")
    out.sort(key=lambda f: f["severity"] != "high")
    return out


def top_processes(sort_by: str = "cpu", limit: int = 10) -> list[dict[str, Any]]:
    """Prozesse nach Last. cpu_percent ist der Anteil an der GESAMTEN CPU (0–100), nicht je Kern."""
    ncpu = psutil.cpu_count() or 1
    procs = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
        try:
            info = p.info
            name = info["name"] or ""
            if info["pid"] == 0 or name.lower() in IDLE_NAMES:
                continue  # Leerlaufprozess ist keine Last
            procs.append({"pid": info["pid"], "name": name,
                          "cpu_percent": _round((info["cpu_percent"] or 0.0) / ncpu),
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

    @reg.tool("system_status", "Aktuelle Messwerte des Computers: bereits ausgewertete Auffälligkeiten "
              "(findings), CPU, RAM, Datenträger (freier und belegter Platz je Laufwerk), Grafikkarte (Auslastung, VRAM), Temperaturen (falls vom System "
              "geliefert), Akku, Zeit seit dem Systemstart und die Prozesse mit der höchsten CPU-Last.",
              schema(), Level.READ, category="system")
    async def system_status(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        await asyncio.sleep(0.3)  # kurzes Messfenster für sinnvolle CPU-Werte
        return ToolResult(True, await asyncio.to_thread(snapshot, True, 0.0))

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
                                 "timezone": tz_name(now)})
