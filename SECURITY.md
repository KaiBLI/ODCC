# Security Policy

## Supported version

Security reports for the current beta should target `v0.5.0-beta.3`.

## Deployment model

ODCC `v0.5.0-beta.3` is intended for a trusted private management network.
The web interface should not be exposed directly to the public Internet.

The current beta does not claim to be a hardened Internet-facing control
plane.

Recommended deployment controls include:

- firewall access to the management LAN only;
- VPN access for remote administration;
- reverse proxy authentication if remote web access is required;
- TLS termination at a trusted reverse proxy;
- regular Debian security updates;
- unique operating-system credentials;
- backups of ODCC and multiplex configuration.

## Reporting a security issue

Do not publish a working exploit, credentials, private stream URLs or other
sensitive operational information in a public GitHub issue.

For a public issue, describe the affected ODCC version and the general impact
without including secrets. A private reporting channel can be added to the
repository before wider deployment.

## Privileged helpers

Some ODCC management functions interact with Supervisor and system
configuration. These operations should be treated as privileged and should
not be made reachable from untrusted networks.

## Third-party components

Security issues in ODR-mmbTools, FFmpeg, Debian, Supervisor or Python
dependencies should also be checked against the corresponding upstream
project.
