# ADR-0002: MRTT 1.1 as a separate desktop transport

## Status

Accepted for the Windows x64 build requested on 2026-12-04.

## Date

2026-12-04

## Context

### Problem Statement

MRTT 1.1 replaces the previous Rust/CSQTT wire protocol with Go DTLS-SRTP /
WRAP-SRTP. The installed Rawline 1.2.2.3 cannot connect to that server. A
server-bound account also needs a pinned HTTPS credential exchange through
MDTT when direct access to the VPS is blocked.

### Constraints

- Existing stored MRTT profiles and legacy deployments must keep their protocol.
- The running portable application and its user database must not be replaced.
- The requested deliverable is a separate Windows x64 portable package.
- Account secrets must not enter process arguments or public logs.

### Requirements

- Import official MRTT v2 links with `sa` and v3 links with `binding`.
- Preserve binding certificates, DNS domain/key and grants through serialization.
- Use the upstream SRTP and TURN protocol, with desktop packet I/O.
- Keep child processes owned by the bridge and permitted by the kill switch.

## Decision

Retain `mrtt-transport` for MRTT 1.0. Add pinned `mrtt-v11-transport` and
`mdtt-client` binaries from MRTT commit
`983268482f19d00dab0c147cff423fb8edf8f161`. The existing qWDTT executable
selects a separate 1.1 bridge when its private JSON specifies
`mrtt_version: "1.1"`. Missing version means 1.0.

### Architecture Diagram

Rawline / RawlineCore → authenticated local SOCKS → qWDTT IP netstack →
loopback IP packets → MRTT 1.1 TURN/SRTP → server.

The MRTT child obtains credentials using pinned HTTPS through its MDTT child.
Windows supplies the physical network's DNS servers; virtual Rawline DNS is
excluded. The new children receive the same direct-routing/kill-switch treatment
as the existing native transports.

### Key Interfaces

- Private bridge JSON carries protocol version, peer/password, `server_access`
  or `turn_binding`, worker count, SRTP mode and loopback/SOCKS endpoints.
- Password/device and binding secrets enter the child's environment.
- The desktop patch emits a base64 `MRTT11_CONFIG|...` event only after the
  server's RAWCONF handshake. Raw upstream logs are not forwarded to the UI.
- The existing raw packet netstack and authenticated SOCKS server remain in use.

## Alternatives Considered

### Alternative 1: Replace the existing MRTT binary

- **Description**: Give the new Go client the old executable name.
- **Pros**: Smaller package.
- **Cons**: Existing saved profiles silently change wire protocol and CLI.
- **Rejection Reason**: Breaks legacy server compatibility.

### Alternative 2: Rewrite TURN/SRTP inside Rawline

- **Description**: Port the new protocol into the existing bridge.
- **Pros**: One process fewer.
- **Cons**: Duplicate security-sensitive protocol and maintenance work.
- **Rejection Reason**: The pinned upstream implementation already exists.

## Consequences

### Positive

Legacy profiles stay intact. Server-bound account links need no personal VK
session on each desktop. Native protocol fixes can be updated independently.

### Negative

The package carries both protocol generations and an additional DNS helper.
The initial 1.1 path supports server-bound accounts, not desktop personal-account
login. Existing deployment tools still manage the old server protocol.

### Risks

Imported grants must match the peer and provider; TLS pins and DNS parameters
are validated before launch. Helpers must bypass the tunnel to avoid recursion.
Lifecycle ownership and cancellation must also stop the MDTT descendant.

## Performance Implications

- **CPU/Memory**: An additional Go transport process for an active 1.1 profile;
  only the selected protocol generation runs. No speed claim before measurement.
- **Load Time**: Initial MDTT qualification and TURN lease acquisition precede
  the tunnel handshake.
- **Network**: MDTT carries the credential exchange; payload uses TURN/SRTP.

## Migration Plan

Build 1.2.2.4 separately. Test import, persistence, pinned credential acquisition,
raw packet handshake, authenticated SOCKS traffic and shutdown. Bind a real
server VK account and verify it before moving ordinary users to new profiles.

## Validation Criteria

Go bridge/upstream tests, invalid-binding rejection, packaged C++ import and
bridge preparation tests, a Windows ZIP with both generations and source notices,
and a real server traffic check. A controlled TURN fixture proves protocol and
desktop integration; it does not prove VK or a particular SIM works.

## Related Decisions

- [ADR-0001: resumable CI](adr-0001-resumable-ci.md)
- [Build pipeline](../BUILD_PIPELINE.md)
