# Contributing to OpenDAB Control Center

Thank you for your interest in ODCC.

ODCC is currently a source-available, non-commercial beta project. By
submitting a contribution, you agree that the contribution may be distributed
as part of ODCC under the repository's current license.

## Before opening a pull request

- Test against Debian 13 / aarch64 where possible.
- Do not include production stream URLs, passwords, tokens or private logs.
- Preserve the existing GUI layout unless a UI change is the purpose of the PR.
- Avoid reintroducing removed legacy process managers.
- Keep configuration changes backwards-safe.
- Include reproduction steps for bug fixes.
- Include tests or a repeatable verification procedure.

## Bug reports

Please include:

- ODCC version;
- Debian version and architecture;
- Raspberry Pi/model or other hardware;
- relevant ODR component versions;
- exact steps to reproduce;
- expected behaviour;
- actual behaviour;
- relevant sanitized logs.

## Pull requests

Keep each pull request focused on one problem or feature. Explain operational
impact, migration requirements and whether any Supervisor process must restart.

## Coding principles

ODCC is a broadcast control application. Reliability and predictable runtime
behaviour take priority over cosmetic refactoring.

Changes should fail safely and should not silently overwrite production
configuration.
