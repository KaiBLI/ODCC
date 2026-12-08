"""ODR-DabMux remote control over its telnet port (remotecontrol { telnetport }).

The management port only reports statistics; changes go through the remote control. ODCC
uses it to switch a subchannel's ZMQ input on and off without restarting the mux:

    set sub_radio3 enable 0     -> "ok"
    get sub_radio3 enable       -> "true" / "false"

ODR-DynamicDabMux also takes a service's place in the service list:

    set srv_radio3 hidden 1     -> "ok"     (a service)
    set comp_radio4 hidden 1    -> "ok"     (a secondary component, on its own)
    get srv_radio3 hidden       -> "1" / "0"

The module name is the subchannel's block name in dabmux.conf. The server listens on
localhost only, sends a banner ending in the "> " prompt, and answers each command with the
reply text (no line ending) followed by the next "> " prompt.
"""
import socket
import time

PROMPT = b"> "


class RemoteControlError(RuntimeError):
    pass


class RemoteControl:
    def __init__(self, port, host="127.0.0.1", timeout=3.0):
        self.port = int(port)
        self.host = host
        self.timeout = timeout
        self.sock = None

    def __enter__(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._read_until_prompt()  # the banner
        return self

    def __exit__(self, *exc):
        try:
            self.sock.sendall(b"quit\n")
        except OSError:
            pass
        self.sock.close()
        self.sock = None

    def _read_until_prompt(self):
        data = b""
        deadline = time.monotonic() + self.timeout
        while not data.endswith(PROMPT):
            if time.monotonic() > deadline:
                raise RemoteControlError(f"no prompt from ODR-DabMux on port {self.port}")
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RemoteControlError(f"ODR-DabMux closed the remote control on port {self.port}")
            data += chunk
        return data[:-len(PROMPT)].decode("utf-8", "replace").strip()

    def command(self, line):
        if "\n" in line or "\r" in line:
            raise ValueError("one command per line")
        self.sock.sendall(line.encode("utf-8") + b"\n")
        return self._read_until_prompt()

    def get(self, module, parameter):
        return self.command(f"get {module} {parameter}")

    def set(self, module, parameter, value):
        reply = self.command(f"set {module} {parameter} {value}")
        if reply != "ok":
            raise RemoteControlError(f"set {module} {parameter} {value}: {reply}")
        return reply

    def input_enabled(self, subchannel):
        """True/False, or raises RemoteControlError (e.g. the input isn't a ZMQ input)."""
        reply = self.get(subchannel, "enable")
        if reply in ("true", "1"):
            return True
        if reply in ("false", "0"):
            return False
        raise RemoteControlError(f"get {subchannel} enable: {reply}")

    def set_input_enabled(self, subchannel, enabled):
        self.set(subchannel, "enable", 1 if enabled else 0)

    def service_hidden(self, service):
        """ODR-DynamicDabMux only: whether the service (srv_radioN) or secondary component
        (comp_radioN) is out of the service list. The applied state, which follows a set within 480 ms (later while an announced
        reconfiguration is pending)."""
        reply = self.get(service, "hidden")
        if reply in ("1", "true"):
            return True
        if reply in ("0", "false"):
            return False
        raise RemoteControlError(f"get {service} hidden: {reply}")

    def set_service_hidden(self, service, hidden):
        self.set(service, "hidden", 1 if hidden else 0)
