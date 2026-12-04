import os
import shutil
import time

def read_temp():
    try:
        return round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except Exception:
        return None

def cpu_load():
    try:
        return round(os.getloadavg()[0], 2)
    except Exception:
        return 0

def memory():
    data = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":")
                data[k] = int(v.strip().split()[0])
        total = data["MemTotal"]
        free = data["MemAvailable"]
        used = total - free
        return round((used / total) * 100, 1)
    except Exception:
        return 0

def disk():
    try:
        d = shutil.disk_usage("/")
        return round((d.used / d.total) * 100, 1)
    except Exception:
        return 0

def uptime():
    try:
        sec = int(float(open("/proc/uptime").read().split()[0]))
        days = sec // 86400
        hours = (sec % 86400) // 3600
        minutes = (sec % 3600) // 60
        return f"{days}d {hours}h {minutes}m"
    except Exception:
        return "unknown"

def system_info():
    return {
        "cpu_load": cpu_load(),
        "ram_percent": memory(),
        "disk_percent": disk(),
        "temperature": read_temp(),
        "uptime": uptime(),
        "time": time.strftime("%H:%M:%S")
    }
