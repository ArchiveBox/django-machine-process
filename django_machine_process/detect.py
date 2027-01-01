import math
import os
import platform
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from datetime import datetime
from ipaddress import IPv4Address, ip_address
from pathlib import Path
from typing import Any

import machineid  # https://github.com/keygen-sh/py-machineid
import psutil
from rich import print

PACKAGE_DIR = Path(__file__).parent
DATA_DIR = Path(os.getcwd()).resolve()
LOW_DISK_THRESHOLD_GB = 1.0
_host_cpu_sample: dict[str, Any] | None = None


def cgroup_paths() -> list[Path]:
    root = Path("/sys/fs/cgroup")
    paths = [root]
    try:
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                current = root / line[3:].lstrip("/")
                if current.is_dir() and current.is_relative_to(root):
                    paths = [current, *[parent for parent in current.parents if parent.is_relative_to(root)]]
                break
    except OSError:
        pass
    return paths


def cpu_load_percent(load: float, capacity: float) -> float:
    # One runnable task per available core is 100%. Keep fractional quotas
    # and excess demand intact until the UI rounds the displayed percentage.
    # Express load relative to available CPU capacity. A result above 100 means demand exceeds capacity.
    return 100 * load / capacity


def cpu_capacity() -> float:
    # Return the number of CPU cores available to the process.
    #
    # Linux CPU affinity and quotas can limit this to a fraction of a core.
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    for path in cgroup_paths():
        try:
            quota, period = (path / "cpu.max").read_text().split()
            if quota != "max":
                cpus = min(cpus, int(quota) / int(period))
        except (OSError, ValueError, ZeroDivisionError):
            continue
    return float(cpus)


def _cpu_stats(previous: dict[str, Any] | None) -> dict[str, Any]:

    stats: dict[str, Any] = {"sampled_at": time.time(), "cpu_capacity": cpu_capacity(), "load_avg": None}
    group = cgroup_paths()[0]
    # A private cgroup namespace can mount its own group at /. cpu.max
    # distinguishes it from the host root even with an unlimited quota.
    if not (group / "cpu.max").exists():
        if not (
            os.environ.get("IN_DOCKER") in ("1", "true", "True", "TRUE", "yes")
            or Path("/.dockerenv").exists()
            or Path("/run/.containerenv").exists()
            or group != Path("/sys/fs/cgroup")
        ):
            stats["load_avg"] = list(psutil.getloadavg())
        return stats

    # Linux loadavg is host-wide. Read only this group's counters. Parent
    # limits constrain capacity, but parent usage would include siblings.
    # Throttled time estimates demand beyond quota, not a runnable task count.
    try:
        counters = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
        stats["usage_usec"] = int(counters["usage_usec"])
        stats["throttled_usec"] = int(counters["throttled_usec"])
    except (OSError, KeyError, ValueError):
        return stats
    if not previous or "throttled_usec" not in previous:
        return stats
    seconds = stats["sampled_at"] - previous["sampled_at"]
    used = stats["usage_usec"] - previous["usage_usec"]
    throttled = stats["throttled_usec"] - previous["throttled_usec"]
    if seconds <= 0 or min(used, throttled) < 0:
        return stats
    # Reuse the existing sample intervals. Heartbeats and UI refreshes can
    # be irregular, so weight each average by elapsed time, not poll count.
    load = (used + throttled) / (seconds * 1_000_000)
    averages = previous["load_avg"] or [load] * 3
    stats["load_avg"] = [load + (old - load) * math.exp(-seconds / window) for old, window in zip(averages, (60, 300, 900))]
    return stats


def _disk_io(data_dir: Path, stats: dict[str, Any], previous: dict[str, Any] | None, subdir: str | None) -> None:
    # Read the mount table once. Never resolve, open or benchmark the data directory
    # here: it can be a separate remote mount that is already stalling.
    mounts = sorted(psutil.disk_partitions(all=True), key=lambda p: len(p.mountpoint), reverse=True)
    path = data_dir.absolute()
    mount = next((p for p in mounts if path.is_relative_to(p.mountpoint)), None)
    child = next((p for p in mounts if (path / subdir).is_relative_to(p.mountpoint)), None) if subdir else None
    # Mount sources can contain credentials. Only expose local device names,
    # never remote URLs, mount options or Docker's backing directories.
    device = mount.device if mount and mount.device.startswith("/dev/") else None
    disk = psutil.disk_io_counters(perdisk=True).get(device.removeprefix("/dev/")) if device else None
    measured = device if disk else None
    if disk is None:
        # Overlay, network mounts and virtual volumes often have no matching
        # block counters. Host totals cannot diagnose a particular mount.
        disk = psutil.disk_io_counters()
    if disk is None:
        return

    # The shared sample survives a change of HTTP worker between polls.
    # A remount or counter reset starts a new interval.
    current = stats["io_sample"] = {
        "device": measured,
        "operations": disk.read_count + disk.write_count,
        "bytes": disk.read_bytes + disk.write_bytes,
        "io_ms": disk.read_time + disk.write_time,
        "busy_ms": getattr(disk, "busy_time", None) if measured else None,
    }
    last = (previous or {}).get("io_sample")
    if not previous or not last or last["device"] != measured:
        return
    seconds = stats["sampled_at"] - previous["sampled_at"]
    operations = current["operations"] - last["operations"]
    transferred = current["bytes"] - last["bytes"]
    io_ms = current["io_ms"] - last["io_ms"]
    if seconds <= 0 or min(operations, transferred, io_ms) < 0:
        return
    busy = None
    if current["busy_ms"] is not None and last["busy_ms"] is not None:
        busy = min(100, max(0, (current["busy_ms"] - last["busy_ms"]) / (seconds * 1000) * 100))
    stats["io"] = {
        "path": str(path),
        "mountpoint": mount.mountpoint if mount else None,
        "filesystem": mount.fstype if mount else None,
        "device": measured,
        "mount_device": device,
        "operations_per_second": round(operations / seconds),
        "bytes_per_second": round(transferred / seconds),
        "mean_io_ms": round(io_ms / operations, 2) if operations else None,
        "busy_percent": round(busy, 1) if busy is not None else None,
    }

    if subdir:
        stats["io"][subdir] = (
            {
                "mountpoint": child.mountpoint,
                "filesystem": child.fstype,
                "device": child.device if child.device.startswith("/dev/") else None,
            }
            if child and child != mount
            else None
        )


def get_live_system_stats(data_dir: Path, *, subdir: str | None = None, previous: dict[str, Any] | None = None) -> dict[str, Any]:
    """Sample CPU, memory and disk use for a background monitor.

    Pass the previous result to calculate changes such as disk transfer rates.
    """
    sampled_at = time.time()
    stats: dict[str, Any] = {"sampled_at": sampled_at, "io": None}
    try:
        stats.update(_cpu_stats(previous), cpu_count=psutil.cpu_count())
        if stats["load_avg"] is not None:
            stats["cpu_percent"] = cpu_load_percent(stats["load_avg"][0], stats["cpu_capacity"])
    except (OSError, AttributeError):
        pass
    try:
        memory = psutil.virtual_memory()
        stats.update(memory_available_bytes=memory.available, memory_total_bytes=memory.total)
        for path in cgroup_paths():
            try:
                limit = int((path / "memory.max").read_text())
                used = int((path / "memory.current").read_text())
                if limit < memory.total:
                    stats["container_memory_limit_bytes"] = min(limit, stats.get("container_memory_limit_bytes", limit))
                    stats["container_memory_available_bytes"] = min(
                        max(0, limit - used),
                        stats.get("container_memory_available_bytes", limit),
                    )
            except (OSError, ValueError):
                continue
    except (OSError, psutil.Error):
        pass
    try:
        swap = psutil.swap_memory()
        stats.update(swap_total_bytes=swap.total, swap_free_bytes=swap.free)
    except (OSError, psutil.Error):
        pass
    try:
        usage = psutil.disk_usage(str(data_dir))
        stats.update(disk_free_bytes=usage.free, disk_total_bytes=usage.total)
    except (OSError, psutil.Error):
        pass
    try:
        _disk_io(data_dir, stats, previous, subdir)
    except (OSError, psutil.Error):
        pass

    return stats


def _run_abxpkg_host_binary(name: str, *args: str, env_root=None) -> subprocess.CompletedProcess[str]:
    # EnvProvider can only load binaries on this PATH. Avoid loading the
    # package-provider stack and resolving configuration for absent tools.
    if shutil.which(name) is None:
        raise FileNotFoundError(name)
    from abxpkg import EnvProvider

    if env_root is None:
        return subprocess.run([name, *args], capture_output=True, text=True, check=True)
    env_root = env_root()
    provider = EnvProvider(install_root=env_root, PATH=os.environ["PATH"])
    if name == "system_profiler":
        provider = provider.get_provider_with_overrides(
            overrides={name: {"version": platform.mac_ver()[0] or "0.0.0"}},
        )
    elif name == "lsb_release":
        provider = provider.get_provider_with_overrides(
            overrides={name: {"version": "1.0.0"}},
        )
    loaded = provider.load(name)
    if loaded is None or loaded.loaded_abspath is None:
        raise RuntimeError(f"abxpkg could not resolve {name}")
    projection = Path(loaded.loaded_abspath)
    expected_projection = env_root / "bin" / name
    if projection != expected_projection or not projection.is_symlink() or not os.access(projection, os.X_OK):
        raise RuntimeError(f"abxpkg did not project {name} into {expected_projection}")
    return subprocess.run([str(projection), *args], capture_output=True, text=True, check=True)


def get_vm_info(*, env_root=None):
    hw_in_docker = bool(os.getenv("IN_DOCKER", False) in ("1", "true", "True", "TRUE"))
    hw_in_vm = False
    try:
        # check for traces of docker/containerd/podman in cgroup
        with open("/proc/self/cgroup") as procfile:
            for line in procfile:
                cgroup = line.strip()  # .split('/', 1)[-1].lower()
                if "docker" in cgroup or "containerd" in cgroup or "podman" in cgroup:
                    hw_in_docker = True
    except Exception:
        pass

    hw_manufacturer = "Docker" if hw_in_docker else "Unknown"
    hw_product = "Container" if hw_in_docker else "Unknown"
    try:
        hw_uuid = machineid.id()
    except machineid.MachineIdNotFound:
        hw_uuid = "Unknown"

    if platform.system().lower() == "darwin":
        # Get macOS machine info
        hw_manufacturer = "Apple"
        hw_product = "Mac"
        try:
            result = _run_abxpkg_host_binary("system_profiler", "SPHardwareDataType", env_root=env_root)
            for line in result.stdout.split("\n"):
                if "Model Name:" in line:
                    hw_product = line.split(":", 1)[-1].strip()
                elif "Model Identifier:" in line:
                    hw_product += " " + line.split(":", 1)[-1].strip()
                elif "Hardware UUID:" in line:
                    hw_uuid = line.split(":", 1)[-1].strip()
        except Exception:
            pass
    else:
        # Linux already exposes the SMBIOS identity in sysfs. Read each field
        # independently: product_uuid may require root even when the names are
        # readable. Resolving dmidecode adds subprocesses and still cannot read
        # hardware hidden by a container or an unprivileged account.
        identity = {"sys_vendor": hw_manufacturer, "product_name": hw_product, "product_uuid": hw_uuid}
        for field in identity:
            try:
                identity[field] = (Path("/sys/class/dmi/id") / field).read_text().strip() or identity[field]
            except OSError:
                pass
        hw_manufacturer, hw_product, hw_uuid = (identity[field] for field in ("sys_vendor", "product_name", "product_uuid"))

    # Check for VM fingerprint in manufacturer/product name
    if "qemu" in hw_product.lower() or "vbox" in hw_product.lower() or "lxc" in hw_product.lower() or "vm" in hw_product.lower():
        hw_in_vm = True

    # pmap reads the same kernel mappings; no executable is needed to detect
    # user-mode QEMU in containers whose init is running under emulation.
    try:
        if "qemu" in Path("/proc/1/maps").read_text().lower():
            hw_in_vm = True
    except OSError:
        pass

    return {
        "hw_in_docker": hw_in_docker,
        "hw_in_vm": hw_in_vm,
        "hw_manufacturer": hw_manufacturer,
        "hw_product": hw_product,
        "hw_uuid": hw_uuid,
    }


def get_public_ip(*, env_root=None) -> str:
    try:
        # OpenDNS returns the public source address of the direct DNS query.
        result = _run_abxpkg_host_binary(
            "dig",
            "-4",
            "+short",
            "+time=2",
            "+tries=1",
            "myip.opendns.com",
            "@resolver1.opendns.com",
            env_root=env_root,
        )
        address = IPv4Address(result.stdout.strip())
        if address.is_global:
            return str(address)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        pass

    try:
        # Restrictive networks can block direct DNS while allowing HTTPS.
        with urllib.request.urlopen("https://whatismyip.akamai.com/", timeout=5) as response:
            address = ip_address(response.read(128).decode("ascii").strip())
        if address.is_global:
            return str(address)
    except (OSError, ValueError):
        pass

    return "127.0.0.1"


def get_local_ip(remote_ip: str = "1.1.1.1", remote_port: int = 80) -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((remote_ip, remote_port))
            return s.getsockname()[0]
    except Exception:
        pass
    return "127.0.0.1"


def ip_addrs(addrs):
    return (a for a in addrs if a.family == socket.AF_INET)


def mac_addrs(addrs):
    return (a for a in addrs if a.family == psutil.AF_LINK)


def get_dns_server(*, env_root=None) -> str:
    # Linux exposes the configured resolver directly. Starting a subprocess
    # and resolving an unrelated public domain delays startup
    # on slow/offline networks without improving its network attribution.
    if platform.system() == "Linux":
        try:
            for line in Path("/etc/resolv.conf").read_text().splitlines():
                fields = line.split()
                if len(fields) >= 2 and fields[0] == "nameserver":
                    return str(ip_address(fields[1]))
        except (OSError, ValueError):
            pass
    try:
        result = _run_abxpkg_host_binary("dig", "example.com", "A", env_root=env_root).stdout
        return result.split(";; SERVER: ", 1)[-1].split("\n")[0].split("#")[0].strip()
    except Exception:
        try:
            return Path("/etc/resolv.conf").read_text().split("nameserver ", 1)[-1].split("\n")[0].strip()
        except Exception:
            print("[red]:warning: WARNING: Could not determine DNS server, using 127.0.0.1[/red]")
            return "127.0.0.1"


def get_host_network(*, env_root=None) -> dict[str, Any]:
    """Find the active network interface and its local, public and DNS addresses.

    Public IP detection can contact external services.
    """
    default_gateway_local_ip = get_local_ip()
    gateways = psutil.net_if_addrs()

    for interface, ips in gateways.items():
        for local_ip in ip_addrs(ips):
            if default_gateway_local_ip == local_ip.address:
                # Layer-3 tunnels such as WireGuard have IP addresses but no MAC.
                mac = next(mac_addrs(ips), None)
                mac_address = mac.address if mac else ""
                public_ip = get_public_ip(env_root=env_root)
                return {
                    "hostname": max([socket.gethostname(), platform.node()], key=len),
                    "iface": interface,
                    "mac_address": mac_address,
                    "ip_local": local_ip.address,
                    "ip_public": public_ip,
                    # "is_behind_nat": local_ip.address != public_ip,
                    "dns_server": get_dns_server(env_root=env_root),
                }

    raise Exception("Could not determine host network info")


def get_os_info() -> dict[str, Any]:
    """Return operating system and architecture details for a machine record."""
    os_release = platform.release()
    if platform.system().lower() == "darwin":
        os_release = "macOS " + platform.mac_ver()[0]
    else:
        try:
            # os-release is the distribution's canonical metadata. Reading it
            # avoids resolving and launching lsb_release on every new process.
            release = platform.freedesktop_os_release()
            os_release = release.get("PRETTY_NAME") or release.get("NAME") or os_release
        except OSError:
            pass

    return {
        "os_arch": platform.machine(),
        "os_family": platform.system().lower(),
        "os_platform": platform.platform(),
        "os_kernel": platform.version(),
        "os_release": os_release,
    }


def read_pressure(path: Path, signal: str) -> tuple[int, float]:
    """Read a Linux pressure file for `some` or `full` stalls.

    Return total stalled microseconds and the ten-second average percentage.
    """
    line = next(line for line in path.read_text().splitlines() if line.startswith(f"{signal} "))
    fields = dict(field.split("=", 1) for field in line.split()[1:])
    return int(fields["total"]), float(fields["avg10"])


def get_host_stats(*, package_dir=PACKAGE_DIR, tmp_dir: str | None = None) -> dict[str, Any]:
    """Collect machine statistics, including CPU, memory and disk space for program and temporary files."""
    global _host_cpu_sample

    try:
        # disk_usage only needs the filesystem. Sampling each runner's
        # heartbeat must not create and remove a directory on that volume.
        # During init the runner's tmp directory may not exist yet. Its
        # nearest existing parent is on the filesystem that will hold it.
        tmp_path = Path(tmp_dir or os.environ.get("TMP_DIR") or tempfile.gettempdir())
        while not tmp_path.exists() and tmp_path != tmp_path.parent:
            tmp_path = tmp_path.parent
        tmp_usage = psutil.disk_usage(str(tmp_path))
        # Use full-stall PSI to measure memory pressure. Cached RAM can
        # be reclaimed, so bytes in use cannot stand in for memory pressure.
        pressure = {}
        for path in [*(group / "memory.pressure" for group in cgroup_paths()), Path("/proc/pressure/memory")]:
            try:
                _, avg10 = read_pressure(path, "full")
                pressure["memory"] = max(pressure.get("memory", 0), avg10)
            except (OSError, ValueError, KeyError, StopIteration):
                continue
        app_usage = psutil.disk_usage(str(package_dir))
        data_usage = psutil.disk_usage(str(DATA_DIR))
        mem_usage = psutil.virtual_memory()
        try:
            swap_usage = psutil.swap_memory()
            swap_used_pct = swap_usage.percent
            swap_used_gb = round(swap_usage.used / 1024 / 1024 / 1024, 3)
            swap_free_gb = round(swap_usage.free / 1024 / 1024 / 1024, 3)
        except OSError:
            # Some sandboxed environments deny access to swap stats
            swap_used_pct = 0.0
            swap_used_gb = 0.0
            swap_free_gb = 0.0
        _host_cpu_sample = cpu = _cpu_stats(_host_cpu_sample)
        return {
            "sampled_at": cpu["sampled_at"],
            "cpu_boot_time": datetime.fromtimestamp(psutil.boot_time()).isoformat(),
            "cpu_count": psutil.cpu_count(logical=False),
            "cpu_capacity": cpu["cpu_capacity"],
            "pressure_percent": pressure,
            "cpu_load": cpu["load_avg"],
            "mem_virt_used_pct": mem_usage.percent,
            "mem_virt_used_gb": round(mem_usage.used / 1024 / 1024 / 1024, 3),
            "mem_virt_free_gb": round(mem_usage.free / 1024 / 1024 / 1024, 3),
            "mem_swap_used_pct": swap_used_pct,
            "mem_swap_used_gb": swap_used_gb,
            "mem_swap_free_gb": swap_free_gb,
            "disk_tmp_used_pct": tmp_usage.percent,
            "disk_tmp_used_gb": round(tmp_usage.used / 1024 / 1024 / 1024, 3),
            "disk_tmp_free_gb": round(tmp_usage.free / 1024 / 1024 / 1024, 3),  # in GB
            "disk_app_used_pct": app_usage.percent,
            "disk_app_used_gb": round(app_usage.used / 1024 / 1024 / 1024, 3),
            "disk_app_free_gb": round(app_usage.free / 1024 / 1024 / 1024, 3),
            "disk_data_used_pct": data_usage.percent,
            "disk_data_used_gb": round(data_usage.used / 1024 / 1024 / 1024, 3),
            "disk_data_free_gb": data_usage.free / 1024**3,
        }
    except Exception:
        return {}


def get_host_guid() -> str:
    """Return a machine identifier derived from the system ID and processor architecture.

    If the system ID is unavailable, the hostname takes its place.
    """
    import hashlib

    try:
        identity = machineid.id()
    except machineid.MachineIdNotFound:
        identity = socket.gethostname()
    return hashlib.sha256(f"{identity}:{platform.machine()}".encode()).hexdigest()
