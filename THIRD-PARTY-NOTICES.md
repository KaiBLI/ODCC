# Third-Party Notices

ODCC integrates with and/or depends on third-party software. Those components
are not relicensed under the ODCC Source Available Non-Commercial License.

Important upstream projects include:

- ODR-mmbTools / Open Digital Radio
- FFmpeg
- FastAPI and its Python dependencies
- Supervisor
- Debian GNU/Linux packages
- EDInbark (optional, GPLv2): https://github.com/KaiBLI/Edinbark. Not part of ODCC's
  source: `install-edinbark.sh` builds its stream server from that repository, and
  ODCC only talks to it over HTTP, as a separate program.

ODR-mmbTools components retain their upstream licenses. Consult the installed
packages and upstream repositories for exact license texts applicable to each
component.

Open Digital Radio: https://www.opendigitalradio.org/
GitHub: https://github.com/Opendigitalradio
