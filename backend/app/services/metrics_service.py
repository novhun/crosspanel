"""
Persistent System & Resource Telemetry Collector (SQLite backed).
Samples real host CPU, RAM, Disk, Network Traffic (Up/Down KB/s & GB), and Disk I/O (Read/Write MB/s)
every 10 seconds and provides time-bucketed queries for 5m, 15m, 1h, 6h, 1d, 7d, this_month, 30d,
or any custom date range.
"""
import asyncio
import os
import platform
import socket
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import psutil
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import AsyncSessionLocal
from app.models.settings import MetricSample


class MetricsService:
    SAMPLE_INTERVAL_SECONDS = 10
    RETENTION_DAYS = 35

    _task: Optional[asyncio.Task] = None
    _last_net: Optional[Tuple[float, int, int]] = None  # (monotonic_ts, bytes_sent, bytes_recv)
    _last_disk: Optional[Tuple[float, int, int]] = None  # (monotonic_ts, read_bytes, write_bytes)
    _last_prune_ts: float = 0.0

    @staticmethod
    def _get_real_disk_usage() -> Tuple[float, float, float]:
        """Return (disk_percent, disk_used_gb, disk_total_gb) using real OS container usage."""
        sys_name = platform.system()
        disk_root = "C:\\" if sys_name == "Windows" else ("/System/Volumes/Data" if sys_name == "Darwin" and os.path.exists("/System/Volumes/Data") else "/")
        try:
            du = psutil.disk_usage(disk_root)
            total_b = int(du.total)
            # On macOS APFS, total - free reflects real allocated space across the container
            used_b = max(int(du.used), max(0, total_b - int(du.free))) if sys_name == "Darwin" else int(du.used)
            pct = round((used_b / total_b) * 100.0, 2) if total_b > 0 else 0.0
            return pct, round(used_b / (1024 ** 3), 2), round(total_b / (1024 ** 3), 2)
        except Exception:
            return 0.0, 0.0, 0.0

    @classmethod
    def _collect_snapshot_sync(cls) -> Dict[str, Any]:
        # If counters are uninitialized, take a brief 0.25s real baseline window so
        # even the very first recorded sample contains real CPU, network & disk I/O rates.
        if cls._last_net is None or cls._last_disk is None:
            psutil.cpu_percent(interval=None)
            t0 = time.monotonic()
            try:
                n0 = psutil.net_io_counters()
                if n0:
                    cls._last_net = (t0, int(n0.bytes_sent), int(n0.bytes_recv))
            except Exception:
                pass
            try:
                d0 = psutil.disk_io_counters()
                if d0:
                    cls._last_disk = (t0, int(d0.read_bytes), int(d0.write_bytes))
            except Exception:
                pass
            time.sleep(0.25)

        now_mono = time.monotonic()
        cpu_pct = float(psutil.cpu_percent(interval=None))
        if cpu_pct <= 0.0:
            cpu_pct = float(psutil.cpu_percent(interval=0.15))

        vm = psutil.virtual_memory()
        ram_pct = round(float(vm.percent), 2)
        ram_used_gb = round(float(vm.used) / (1024 ** 3), 2)
        ram_total_gb = round(float(vm.total) / (1024 ** 3), 2)

        disk_pct, disk_used_gb, disk_total_gb = cls._get_real_disk_usage()

        net_up_kbps = 0.0
        net_down_kbps = 0.0
        net_sent_gb = 0.0
        net_recv_gb = 0.0
        try:
            nio = psutil.net_io_counters()
            if nio:
                net_sent_gb = round(float(nio.bytes_sent) / (1024 ** 3), 3)
                net_recv_gb = round(float(nio.bytes_recv) / (1024 ** 3), 3)
                if cls._last_net is not None:
                    dt = max(now_mono - cls._last_net[0], 0.1)
                    d_sent = max(0, int(nio.bytes_sent) - cls._last_net[1])
                    d_recv = max(0, int(nio.bytes_recv) - cls._last_net[2])
                    net_up_kbps = round((d_sent / 1024.0) / dt, 2)
                    net_down_kbps = round((d_recv / 1024.0) / dt, 2)
                cls._last_net = (now_mono, int(nio.bytes_sent), int(nio.bytes_recv))
        except Exception:
            pass

        disk_read_mbps = 0.0
        disk_write_mbps = 0.0
        try:
            dio = psutil.disk_io_counters()
            if dio:
                if cls._last_disk is not None:
                    dt = max(now_mono - cls._last_disk[0], 0.1)
                    d_read = max(0, int(dio.read_bytes) - cls._last_disk[1])
                    d_write = max(0, int(dio.write_bytes) - cls._last_disk[2])
                    disk_read_mbps = round((d_read / (1024.0 ** 2)) / dt, 3)
                    disk_write_mbps = round((d_write / (1024.0 ** 2)) / dt, 3)
                cls._last_disk = (now_mono, int(dio.read_bytes), int(dio.write_bytes))
        except Exception:
            pass

        load_avg_1m = 0.0
        try:
            if hasattr(os, "getloadavg"):
                load_avg_1m = round(float(os.getloadavg()[0]), 2)
        except Exception:
            pass

        return {
            "recorded_at": datetime.utcnow(),
            "cpu_percent": round(cpu_pct, 2),
            "ram_percent": ram_pct,
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "disk_percent": disk_pct,
            "disk_used_gb": disk_used_gb,
            "disk_total_gb": disk_total_gb,
            "net_up_kbps": net_up_kbps,
            "net_down_kbps": net_down_kbps,
            "net_sent_gb": net_sent_gb,
            "net_recv_gb": net_recv_gb,
            "disk_read_mbps": disk_read_mbps,
            "disk_write_mbps": disk_write_mbps,
            "load_avg_1m": load_avg_1m,
        }

    @classmethod
    async def record_sample(cls, db: Optional[AsyncSession] = None) -> Dict[str, Any]:
        snap = await asyncio.to_thread(cls._collect_snapshot_sync)
        own_session = db is None
        session = AsyncSessionLocal() if own_session else db
        try:
            row = MetricSample(**snap)
            session.add(row)

            # Prune old samples & run log auto-retention policy at most once per hour
            now_mono = time.monotonic()
            if now_mono - cls._last_prune_ts > 3600:
                cls._last_prune_ts = now_mono
                try:
                    from app.services.log_service import get_log_retention_policy, clean_logs

                    policy = await get_log_retention_policy(session)
                    if policy.get("enabled", True):
                        retention_days = int(policy.get("retention_days") or cls.RETENTION_DAYS)
                        metrics_days = int(policy.get("metrics_retention_days") or retention_days)
                        cutoff = datetime.utcnow() - timedelta(days=metrics_days)
                        await session.execute(delete(MetricSample).where(MetricSample.recorded_at < cutoff))
                        await clean_logs(
                            session,
                            category="All",
                            older_than_days=retention_days,
                            include_metrics=False,
                        )
                except Exception:
                    cutoff = datetime.utcnow() - timedelta(days=cls.RETENTION_DAYS)
                    await session.execute(delete(MetricSample).where(MetricSample.recorded_at < cutoff))

            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            if own_session:
                await session.close()
        return snap

    @classmethod
    async def _loop(cls):
        # Prime baseline counters before first persisted sample
        try:
            await asyncio.to_thread(cls._collect_snapshot_sync)
            await asyncio.sleep(1.0)
            await cls.record_sample()
        except Exception:
            pass

        while True:
            try:
                await asyncio.sleep(cls.SAMPLE_INTERVAL_SECONDS)
                await cls.record_sample()
            except asyncio.CancelledError:
                break
            except Exception:
                await asyncio.sleep(cls.SAMPLE_INTERVAL_SECONDS)

    @classmethod
    def start_collector(cls):
        if cls._task is None or cls._task.done():
            cls._task = asyncio.create_task(cls._loop())

    @classmethod
    async def stop_collector(cls):
        if cls._task is not None and not cls._task.done():
            cls._task.cancel()
            try:
                await cls._task
            except asyncio.CancelledError:
                pass
        cls._task = None

    @staticmethod
    def _parse_iso_datetime(raw: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
        if not raw or not raw.strip():
            return None
        val = raw.strip()
        # Support YYYY-MM-DD (date only)
        if len(val) == 10 and val[4] == "-" and val[7] == "-":
            dt = datetime.strptime(val, "%Y-%m-%d")
            return dt.replace(hour=23, minute=59, second=59) if end_of_day else dt
        val = val.replace("Z", "+00:00")
        dt = datetime.fromisoformat(val)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt

    @classmethod
    def resolve_time_window(
        cls,
        range_key: str = "1h",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Tuple[datetime, datetime, int, str]:
        now = datetime.utcnow()
        key = (range_key or "1h").strip().lower()

        if key == "custom" or (start_date or end_date):
            start_dt = cls._parse_iso_datetime(start_date, end_of_day=False)
            end_dt = cls._parse_iso_datetime(end_date, end_of_day=True) or now
            if start_dt is None:
                start_dt = end_dt - timedelta(hours=24)
            if start_dt > end_dt:
                start_dt, end_dt = end_dt, start_dt
            span_sec = max(int((end_dt - start_dt).total_seconds()), 60)
            bucket = max(10, span_sec // 120)
            return start_dt, end_dt, bucket, "custom"

        preset_map: Dict[str, Tuple[timedelta, int]] = {
            "5m": (timedelta(minutes=5), 10),
            "15m": (timedelta(minutes=15), 15),
            "30m": (timedelta(minutes=30), 20),
            "1h": (timedelta(hours=1), 30),
            "6h": (timedelta(hours=6), 180),
            "24h": (timedelta(hours=24), 600),
            "1d": (timedelta(days=1), 600),
            "7d": (timedelta(days=7), 3600),
            "30d": (timedelta(days=30), 14400),
        }

        if key in ("month", "this_month"):
            start_dt = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            span_sec = max(int((now - start_dt).total_seconds()), 300)
            bucket = max(30, span_sec // 120)
            return start_dt, now, bucket, "this_month"

        delta, bucket = preset_map.get(key, (timedelta(hours=1), 30))
        return now - delta, now, bucket, key if key in preset_map else "1h"

    @classmethod
    def _host_info_sync(cls) -> Dict[str, Any]:
        sys_name = platform.system()
        os_label = "macOS" if sys_name == "Darwin" else sys_name
        os_ver = (platform.mac_ver()[0] if sys_name == "Darwin" else platform.release()) or platform.release()
        boot_ts = psutil.boot_time()
        uptime_hours = max(0, int((time.time() - boot_ts) // 3600))
        vm = psutil.virtual_memory()
        disk_pct, disk_used, disk_total = cls._get_real_disk_usage()

        return {
            "hostname": socket.gethostname(),
            "os": f"{os_label} ({platform.machine()}) {os_ver}",
            "uptime_hours": uptime_hours,
            "cpu_cores": psutil.cpu_count(logical=True) or 1,
            "ram_used_gb": round(float(vm.used) / (1024 ** 3), 2),
            "ram_total_gb": round(float(vm.total) / (1024 ** 3), 2),
            "disk_used_gb": disk_used,
            "disk_total_gb": disk_total,
            "disk_percent": round(disk_pct, 1),
        }

    @classmethod
    async def query_history(
        cls,
        db: AsyncSession,
        range_key: str = "1h",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        start_dt, end_dt, bucket_sec, normalized_range = cls.resolve_time_window(
            range_key=range_key,
            start_date=start_date,
            end_date=end_date,
        )

        stmt = (
            select(MetricSample)
            .where(MetricSample.recorded_at >= start_dt, MetricSample.recorded_at <= end_dt)
            .order_by(MetricSample.recorded_at.asc())
        )
        res = await db.execute(stmt)
        rows = list(res.scalars().all())

        # If querying live window and no sample exists yet, record one right now
        if not rows and normalized_range != "custom":
            try:
                await cls.record_sample(db=db)
                res = await db.execute(stmt)
                rows = list(res.scalars().all())
            except Exception:
                pass

        # Downsample into time buckets when raw count exceeds 180 points
        points: List[Dict[str, Any]] = []
        if len(rows) <= 180 or bucket_sec <= cls.SAMPLE_INTERVAL_SECONDS:
            for r in rows:
                points.append({
                    "timestamp": r.recorded_at.isoformat() + "Z",
                    "cpu": round(float(r.cpu_percent or 0.0), 2),
                    "ram": round(float(r.ram_percent or 0.0), 2),
                    "ram_used_gb": round(float(r.ram_used_gb or 0.0), 2),
                    "disk": round(float(r.disk_percent or 0.0), 2),
                    "disk_used_gb": round(float(r.disk_used_gb or 0.0), 2),
                    "net_up_kbps": round(float(r.net_up_kbps or 0.0), 2),
                    "net_down_kbps": round(float(r.net_down_kbps or 0.0), 2),
                    "net_sent_gb": round(float(r.net_sent_gb or 0.0), 3),
                    "net_recv_gb": round(float(r.net_recv_gb or 0.0), 3),
                    "disk_read_mbps": round(float(r.disk_read_mbps or 0.0), 3),
                    "disk_write_mbps": round(float(r.disk_write_mbps or 0.0), 3),
                    "load_avg": round(float(r.load_avg_1m or 0.0), 2),
                })
        else:
            buckets: Dict[int, List[MetricSample]] = {}
            for r in rows:
                epoch = int(r.recorded_at.replace(tzinfo=timezone.utc).timestamp())
                b_key = (epoch // bucket_sec) * bucket_sec
                buckets.setdefault(b_key, []).append(r)

            for b_epoch in sorted(buckets.keys()):
                grp = buckets[b_epoch]
                n = len(grp)
                ts_iso = datetime.utcfromtimestamp(b_epoch).isoformat() + "Z"
                points.append({
                    "timestamp": ts_iso,
                    "cpu": round(sum(float(x.cpu_percent or 0.0) for x in grp) / n, 2),
                    "ram": round(sum(float(x.ram_percent or 0.0) for x in grp) / n, 2),
                    "ram_used_gb": round(sum(float(x.ram_used_gb or 0.0) for x in grp) / n, 2),
                    "disk": round(sum(float(x.disk_percent or 0.0) for x in grp) / n, 2),
                    "disk_used_gb": round(sum(float(x.disk_used_gb or 0.0) for x in grp) / n, 2),
                    "net_up_kbps": round(sum(float(x.net_up_kbps or 0.0) for x in grp) / n, 2),
                    "net_down_kbps": round(sum(float(x.net_down_kbps or 0.0) for x in grp) / n, 2),
                    "net_sent_gb": round(float(grp[-1].net_sent_gb or 0.0), 3),
                    "net_recv_gb": round(float(grp[-1].net_recv_gb or 0.0), 3),
                    "disk_read_mbps": round(sum(float(x.disk_read_mbps or 0.0) for x in grp) / n, 3),
                    "disk_write_mbps": round(sum(float(x.disk_write_mbps or 0.0) for x in grp) / n, 3),
                    "load_avg": round(sum(float(x.load_avg_1m or 0.0) for x in grp) / n, 2),
                })

        def _agg(field: str) -> Dict[str, float]:
            if not points:
                return {"current": 0.0, "avg": 0.0, "min": 0.0, "max": 0.0}
            vals = [float(p[field]) for p in points]
            return {
                "current": round(vals[-1], 2),
                "avg": round(sum(vals) / len(vals), 2),
                "min": round(min(vals), 2),
                "max": round(max(vals), 2),
            }

        from sqlalchemy import func
        from app.services.log_service import format_bytes_human, get_log_retention_policy

        total_stored_samples = 0
        try:
            cnt_res = await db.execute(select(func.count(MetricSample.id)))
            total_stored_samples = int(cnt_res.scalar() or 0)
        except Exception:
            total_stored_samples = len(rows)
        storage_bytes = total_stored_samples * 220
        retention = await get_log_retention_policy(db)

        host = await asyncio.to_thread(cls._host_info_sync)
        return {
            "range": normalized_range,
            "start": start_dt.isoformat() + "Z",
            "end": end_dt.isoformat() + "Z",
            "bucket_seconds": bucket_sec,
            "raw_samples": len(rows),
            "total_stored_samples": total_stored_samples,
            "storage_bytes": storage_bytes,
            "storage_formatted": format_bytes_human(storage_bytes),
            "retention_days": retention.get("metrics_retention_days", 30),
            "retention_enabled": bool(retention.get("enabled", True)),
            "point_count": len(points),
            "host": host,
            "summary": {
                "cpu": _agg("cpu"),
                "ram": _agg("ram"),
                "disk": _agg("disk"),
                "net_up_kbps": _agg("net_up_kbps"),
                "net_down_kbps": _agg("net_down_kbps"),
                "disk_read_mbps": _agg("disk_read_mbps"),
                "disk_write_mbps": _agg("disk_write_mbps"),
                "total_sent_gb": points[-1]["net_sent_gb"] if points else 0.0,
                "total_recv_gb": points[-1]["net_recv_gb"] if points else 0.0,
            },
            "points": points,
        }
