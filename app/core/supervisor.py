from .ensembles import is_program_name
import subprocess

def supervisor_status():
    try:
        return subprocess.check_output(["sudo", "supervisorctl", "status"], text=True, stderr=subprocess.STDOUT)
    except subprocess.CalledProcessError as e:
        return e.output
    except Exception as e:
        return str(e)

def supervisor_action(action: str, name: str):
    allowed_actions = {"start", "stop", "restart"}
    allowed_names = {"odr-dabmux", "odr-audioenc", "opendab-control-center"}
    if action not in allowed_actions:
        return f"Invalid action: {action}"
    if name not in allowed_names and not is_program_name(name):
        return f"Invalid process: {name}"
    try:
        return subprocess.check_output(["sudo", "supervisorctl", action, name], text=True, stderr=subprocess.STDOUT)
    except subprocess.CalledProcessError as e:
        return e.output
