"""Broadcast mode and protection rules for DAB (MP2) and DAB+ subchannels.

Mirrors what ODR-DabMux does with a subchannel:

* MP2 is written as ``type audio`` and DAB+ as ``type dabplus``. ODR-DabMux has
  no ``dab`` type.
* ``protection-profile`` takes ``EEP_A``, ``EEP_B`` or ``UEP``. If it is omitted,
  ``audio`` defaults to UEP and ``dabplus`` to EEP_A.
* UEP (short form) sizes come from ETSI EN 300 401 Table 6. ODR-DabMux finds the
  row by bitrate and protection level. If no row matches, it falls back to EEP
  without any error, so the CU count no longer matches what the app computed.
  This is why :func:`protection_error` rejects such pairs.
"""

DAB = "dab"
DABPLUS = "dabplus"

UEP = "UEP"
EEP_A = "EEP_A"
EEP_B = "EEP_B"
PROFILES = (UEP, EEP_A, EEP_B)

_MP2_NAMES = ("dab", "mp2", "mpeg", "audio", "legacy", "mpeg-layer-2", "mpeg2")
_AAC_NAMES = ("dabplus", "dab+", "aac", "aacplus", "aac-lc", "aaclc", "he-aac", "heaac")

# EN 300 401 Table 6, in the order ODR-DabMux uses (MuxElements.h/.cpp).
# _UEP_LEVEL_IDX holds the protection level minus 1: 4 is level 5 (weakest),
# 0 is level 1 (strongest).
_UEP_BITRATE = (
    32, 32, 32, 32, 32, 48, 48, 48, 48, 48, 56, 56, 56, 56,
    64, 64, 64, 64, 64, 80, 80, 80, 80, 80, 96, 96, 96, 96, 96,
    112, 112, 112, 112, 128, 128, 128, 128, 128, 160, 160, 160, 160, 160,
    192, 192, 192, 192, 192, 224, 224, 224, 224, 224,
    256, 256, 256, 256, 256, 320, 320, 320, 384, 384, 384,
)
_UEP_LEVEL_IDX = (
    4, 3, 2, 1, 0, 4, 3, 2, 1, 0, 4, 3, 2, 1,
    4, 3, 2, 1, 0, 4, 3, 2, 1, 0, 4, 3, 2, 1, 0,
    4, 3, 2, 1, 4, 3, 2, 1, 0, 4, 3, 2, 1, 0,
    4, 3, 2, 1, 0, 4, 3, 2, 1, 0,
    4, 3, 2, 1, 0, 4, 3, 1, 4, 2, 0,
)
_UEP_SIZE_CU = (
    16, 21, 24, 29, 35, 24, 29, 35, 42, 52, 29, 35, 42, 52,
    32, 42, 48, 58, 70, 40, 52, 58, 70, 84, 48, 58, 70, 84, 104,
    58, 70, 84, 104, 64, 84, 96, 116, 140, 80, 104, 116, 140, 168,
    96, 116, 140, 168, 208, 116, 140, 168, 208, 232,
    128, 168, 192, 232, 280, 160, 208, 280, 192, 280, 416,
)

# (bitrate kbps, protection level 1-5) -> subchannel size in CU
UEP_TABLE = {
    (br, idx + 1): cu
    for br, idx, cu in zip(_UEP_BITRATE, _UEP_LEVEL_IDX, _UEP_SIZE_CU)
}

# Capacity units per 8 kbps (EEP-A) or per 32 kbps (EEP-B), for levels 1-4.
_EEP_A_CU_PER_8K = {1: 12, 2: 8, 3: 6, 4: 4}
_EEP_B_CU_PER_32K = {1: 27, 2: 21, 3: 18, 4: 15}


def normalize_broadcast_mode(service):
    """Return 'dab' (MP2) or 'dabplus' (AAC) for a service.

    Uses broadcast_mode if it is set. Otherwise works it out from the encoder
    codec, so older project files still work.
    """
    # Not "transmission_mode": in DAB that means transmission mode I-IV (a multiplex setting).
    value = str(service.get("broadcast_mode") or "").strip().lower()
    if value in _MP2_NAMES:
        return DAB
    if value in _AAC_NAMES:
        return DABPLUS

    enc = service.get("encoder") or {}
    codec = str(enc.get("codec") or service.get("codec") or "aacplus").strip().lower().replace("_", "-")
    return DAB if codec in _MP2_NAMES else DABPLUS


def mux_type(mode):
    """ODR-DabMux subchannel `type` for a broadcast mode."""
    return "audio" if mode == DAB else "dabplus"


def mode_from_mux_type(value):
    """Broadcast mode for an ODR-DabMux subchannel `type` value."""
    return DAB if str(value or "").strip().lower() in _MP2_NAMES else DABPLUS


def default_profile(mode):
    """The profile ODR-DabMux uses when protection-profile is omitted."""
    return UEP if mode == DAB else EEP_A


def normalize_profile(value, mode=DABPLUS):
    """Canonical profile name, or the mode's default if the value is empty or unknown."""
    p = str(value or "").strip().upper().replace("-", "_")
    p = {"EEPA": EEP_A, "EEPB": EEP_B}.get(p, p)
    return p if p in PROFILES else default_profile(mode)


def service_profile(service):
    """Protection profile for a service, falling back to the mode's default."""
    raw = service.get("protection_profile") or service.get("protection-profile") or service.get("profile")
    return normalize_profile(raw, normalize_broadcast_mode(service))


def protection_error(mode, profile, level, bitrate):
    """Return why this combination is invalid, or None if it is valid."""
    try:
        level = int(level)
        bitrate = int(bitrate)
    except (TypeError, ValueError):
        return "protection level and bitrate must be numbers"

    if bitrate <= 0 or bitrate % 8:
        return f"bitrate {bitrate} kbps must be a positive multiple of 8"

    if profile == UEP:
        if mode != DAB:
            return "UEP is only available for MP2 (legacy DAB); DAB+ uses EEP"
        if not 1 <= level <= 5:
            return f"UEP protection level must be 1-5 (got {level})"
        if (bitrate, level) not in UEP_TABLE:
            valid = ", ".join(str(l) for l in uep_levels(bitrate)) or "none"
            return (f"UEP has no profile for {bitrate} kbps at level {level} "
                    f"(valid levels at {bitrate} kbps: {valid}); ODR-DabMux would fall back to EEP")
        return None

    if profile in (EEP_A, EEP_B):
        if not 1 <= level <= 4:
            return f"EEP protection level must be 1-4 (got {level})"
        if profile == EEP_B and bitrate % 32:
            return f"EEP-B needs a bitrate that is a multiple of 32 kbps (got {bitrate})"
        return None

    return f"unknown protection profile {profile!r}"


def service_protection_error(service):
    return protection_error(
        normalize_broadcast_mode(service),
        service_profile(service),
        service.get("protection", 3),
        service.get("bitrate", 0),
    )


def uep_levels(bitrate):
    """Protection levels that have a UEP row for this bitrate."""
    return sorted(level for (br, level) in UEP_TABLE if br == int(bitrate))


def subchannel_cu(profile, level, bitrate):
    """Subchannel size in capacity units, or None if the combination is invalid."""
    level = int(level)
    bitrate = int(bitrate)
    if profile == UEP:
        return UEP_TABLE.get((bitrate, level))
    if profile == EEP_A and level in _EEP_A_CU_PER_8K:
        return bitrate // 8 * _EEP_A_CU_PER_8K[level]
    if profile == EEP_B and level in _EEP_B_CU_PER_32K:
        return bitrate // 32 * _EEP_B_CU_PER_32K[level]
    return None


def protection_label(service):
    """Short label for display, e.g. 'UEP 3', 'EEP 3-A' or 'EEP 2-B'."""
    profile = service_profile(service)
    level = service.get("protection", 3)
    if profile == UEP:
        return f"UEP {level}"
    return f"EEP {level}-{'B' if profile == EEP_B else 'A'}"


def form_rules():
    """Data the service forms' JavaScript uses to offer only valid choices."""
    return {
        "uep": {str(br): uep_levels(br) for br in sorted({b for b, _ in UEP_TABLE})},
    }
