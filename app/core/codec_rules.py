"""Bitrate and sample-rate rules that ODR-AudioEnc enforces for MP2 and DAB+.

From odr-audioenc.cpp and libtoolame-dab/common.c:

* DAB+ (fdk-aac): sample rate 32000 or 48000; bitrate 8-192 kbps.
* MP2 (toolame, -a): sample rate 24000 or 48000. The bitrate must be in the
  MPEG-1 table at 48 kHz or the MPEG-2 LSF table at 24 kHz. An unlisted bitrate
  (72, 88 or 144 at 48 kHz, for example) makes toolame call exit(-1), so the
  encoder dies and supervisor keeps restarting it.
"""

from .protection import DAB, DABPLUS, form_rules as protection_form_rules
from .protection import normalize_broadcast_mode, service_protection_error

DEFAULT_SAMPLE_RATE = 48000

SAMPLE_RATES = {
    DABPLUS: (48000, 32000),
    DAB: (48000, 24000),
}

MP2_BITRATES = {
    48000: (32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    24000: (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}

# Choices the forms offer for DAB+. The encoder accepts any multiple of 8 from 8 to 192.
DABPLUS_BITRATE_CHOICES = (32, 48, 56, 64, 72, 80, 88, 96, 112, 128, 144, 160, 192)

# MP2 channel modes and their odr-audioenc --dabmode letters.
CHANNEL_MODES = ("stereo", "joint", "dual", "mono")
DABMODE_FLAGS = {"stereo": "s", "joint": "j", "dual": "d", "mono": "m"}

# MPEG-1 Layer II (ISO 11172-3) allowed bitrate/mode pairs, which apply to MP2 at 48 kHz.
# toolame doesn't enforce them. MPEG-2 LSF (24 kHz) allows every mode at every bitrate.
MP2_MODE_LIMIT_RATE = 48000
MP2_MONO_ONLY = (32, 48, 56, 80)
MP2_STEREO_ONLY = (224, 256, 320, 384)


def service_sample_rate(service):
    enc = service.get("encoder") or {}
    try:
        return int(enc.get("sample_rate") or service.get("sample_rate") or DEFAULT_SAMPLE_RATE)
    except (TypeError, ValueError):
        return DEFAULT_SAMPLE_RATE


def service_channels(service):
    enc = service.get("encoder") or {}
    try:
        return int(enc.get("channels") or service.get("channels") or 2)
    except (TypeError, ValueError):
        return 2


def default_stereo_mode(mode, channels):
    """Channel mode to use when none was chosen: odr-audioenc picks joint stereo for 2-channel MP2."""
    if int(channels) == 1:
        return "mono"
    return "joint" if mode == DAB else "stereo"


def service_stereo_mode(service):
    """Channel mode the encoder will use.

    DAB+ has no channel-mode setting, so it follows the channel count. MP2 uses
    the stored choice, or the encoder's own default if none is stored.
    """
    mode = normalize_broadcast_mode(service)
    channels = service_channels(service)
    if mode != DAB:
        return default_stereo_mode(mode, channels)
    enc = service.get("encoder") or {}
    stored = str(enc.get("stereo_mode") or service.get("stereo_mode") or "").strip().lower()
    return stored if stored in CHANNEL_MODES else default_stereo_mode(mode, channels)


def dabmode_args(codec, channels=2, stereo_mode=None):
    """odr-audioenc arguments that set the MP2 channel mode; none for DAB+."""
    if normalize_broadcast_mode({"encoder": {"codec": codec}}) != DAB:
        return []
    value = str(stereo_mode or "").strip().lower()
    if value not in CHANNEL_MODES:
        value = default_stereo_mode(DAB, channels)
    return [f"--dabmode={DABMODE_FLAGS[value]}"]


def bitrate_choices(mode, sample_rate=DEFAULT_SAMPLE_RATE, stereo_mode=None):
    if mode != DAB:
        return DABPLUS_BITRATE_CHOICES
    rates = MP2_BITRATES.get(int(sample_rate), ())
    if int(sample_rate) == MP2_MODE_LIMIT_RATE and stereo_mode:
        excluded = MP2_STEREO_ONLY if stereo_mode == "mono" else MP2_MONO_ONLY
        rates = tuple(b for b in rates if b not in excluded)
    return rates


def channel_mode_error(mode, channels, stereo_mode, bitrate, sample_rate=DEFAULT_SAMPLE_RATE):
    """Return why this channel setup is invalid, or None if it is valid."""
    try:
        channels = int(channels)
        bitrate = int(bitrate)
        sample_rate = int(sample_rate)
    except (TypeError, ValueError):
        return "channels, bitrate and sample rate must be numbers"

    if channels not in (1, 2):
        return f"channels must be 1 (mono) or 2 (stereo), got {channels}"
    if mode != DAB:
        return None

    stereo_mode = str(stereo_mode or default_stereo_mode(mode, channels)).strip().lower()
    if stereo_mode not in CHANNEL_MODES:
        return f"unknown MP2 channel mode {stereo_mode!r}"
    if channels == 1 and stereo_mode != "mono":
        return f"MP2 with 1 channel must use mono, not {stereo_mode}"
    if channels == 2 and stereo_mode == "mono":
        return "MP2 mono needs 1 channel"

    if sample_rate == MP2_MODE_LIMIT_RATE:
        if stereo_mode == "mono" and bitrate in MP2_STEREO_ONLY:
            return f"MP2 mono at 48 kHz can't use {bitrate} kbps (mono goes up to 192 kbps)"
        if stereo_mode != "mono" and bitrate in MP2_MONO_ONLY:
            return f"MP2 at 48 kHz allows {bitrate} kbps for mono only, not {stereo_mode}"
    return None


def all_bitrate_options(current=None):
    """Every bitrate any mode or sample rate can use, plus the current value, for the form to filter."""
    values = set(DABPLUS_BITRATE_CHOICES)
    for rates in MP2_BITRATES.values():
        values.update(rates)
    try:
        if current:
            values.add(int(current))
    except (TypeError, ValueError):
        pass
    return sorted(values)


def all_sample_rate_options(current=None):
    values = {rate for rates in SAMPLE_RATES.values() for rate in rates}
    try:
        if current:
            values.add(int(current))
    except (TypeError, ValueError):
        pass
    return sorted(values, reverse=True)


def audio_format_error(mode, bitrate, sample_rate=DEFAULT_SAMPLE_RATE):
    """Return why ODR-AudioEnc would reject this combination, or None if it would accept it."""
    try:
        bitrate = int(bitrate)
        sample_rate = int(sample_rate)
    except (TypeError, ValueError):
        return "bitrate and sample rate must be numbers"

    name = "MP2" if mode == DAB else "DAB+"
    if sample_rate not in SAMPLE_RATES[mode]:
        valid = " or ".join(str(r) for r in sorted(SAMPLE_RATES[mode]))
        return f"{name} needs a sample rate of {valid} Hz (got {sample_rate})"

    if mode == DAB:
        if bitrate not in MP2_BITRATES[sample_rate]:
            valid = ", ".join(str(b) for b in MP2_BITRATES[sample_rate])
            return f"MP2 at {sample_rate // 1000} kHz has no {bitrate} kbps bitrate (valid: {valid})"
        return None

    if not 8 <= bitrate <= 192 or bitrate % 8:
        return f"DAB+ bitrate must be a multiple of 8 from 8 to 192 kbps (got {bitrate})"
    return None


def service_audio_error(service):
    mode = normalize_broadcast_mode(service)
    bitrate = service.get("bitrate", 0)
    sample_rate = service_sample_rate(service)
    enc = service.get("encoder") or {}
    stored_mode = enc.get("stereo_mode") or service.get("stereo_mode")
    return (audio_format_error(mode, bitrate, sample_rate)
            or channel_mode_error(mode, service_channels(service), stored_mode, bitrate, sample_rate))


def service_config_error(service):
    """First problem that would stop the encoder or mux from running this service as configured."""
    return service_audio_error(service) or service_protection_error(service)


def invalid_services(project):
    """Services that would stop the encoder or mux from running as configured.

    Checks every ensemble. Returns a list of {"mux": ensemble index, "ensemble": its label,
    "index": 1-based position in the ensemble, "name", "error"} for each invalid service.
    """
    muxes = project.get("multiplexes") or []
    found = []
    for k, mux in enumerate(muxes):
        for i, service in enumerate(mux.get("services") or [], 1):
            error = service_config_error(service)
            if error:
                found.append({"mux": k, "ensemble": mux.get("label") or f"Ensemble {k + 1}",
                              "index": i, "name": service.get("name") or f"Radio {i}", "error": error})
    if len(muxes) < 2:
        for item in found:
            item["ensemble"] = ""
    return found


def describe_invalid(item):
    where = f"{item['ensemble']}: " if item.get("ensemble") else ""
    return f"{where}Service {item['index']} ({item['name']}): {item['error']}"


class InvalidServicesError(ValueError):
    """Raised instead of deploying a project that has invalid services."""

    def __init__(self, services):
        self.services = list(services)
        self.errors = [describe_invalid(s) for s in self.services]
        super().__init__("deploy refused, invalid services: " + "; ".join(self.errors))


def require_valid_services(project):
    """Raise InvalidServicesError if any service is invalid. Call before writing live config."""
    found = invalid_services(project)
    if found:
        raise InvalidServicesError(found)


def form_rules():
    """Data the form script uses to offer only valid choices."""
    rules = protection_form_rules()
    rules["sampleRates"] = {mode: list(rates) for mode, rates in SAMPLE_RATES.items()}
    rules["bitrates"] = {
        DABPLUS: list(DABPLUS_BITRATE_CHOICES),
        DAB: {str(sr): list(rates) for sr, rates in MP2_BITRATES.items()},
    }
    rules["mp2ModeLimits"] = {
        "sampleRate": MP2_MODE_LIMIT_RATE,
        "monoOnly": list(MP2_MONO_ONLY),
        "stereoOnly": list(MP2_STEREO_ONLY),
    }
    return rules
