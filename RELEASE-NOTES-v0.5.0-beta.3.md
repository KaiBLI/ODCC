# ODCC v0.5.0-beta.3 — Universal Server Beta

Fixes ODR-AudioEnc installation on Debian 13 systems configured with only the
`main` APT component. Debian packages `odr-dabmux` and `odr-padenc` are in main,
while `odr-audioenc` 3.6.0 is in Debian 13 `non-free`.

The installer checks for an `odr-audioenc` candidate first. If none exists, it
adds a dedicated `odcc-non-free.sources` file for Debian 13, refreshes APT, and
continues installation.

Supported: Debian 13 amd64 and arm64.
