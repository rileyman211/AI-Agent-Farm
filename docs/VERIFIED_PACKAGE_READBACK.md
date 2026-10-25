# Verified local package readback

SHIPPING requires existing WATCHDOG and host QA PASS, current physical output
approval and a completed SHIPPING stage. These gates remain separate from
publication, checkout, observed payment and delivery.

Before replacing an accepted local bundle or outbox ZIP, ArtifactStore:

1. Copies only the checked output/QA/shipping/meta inventory and compares its
   hashes with the original files and approved output/evidence snapshot.
2. Writes host bundle and integrity records, seals the complete staged inventory,
   and verifies that assembly preserved approved bytes. The integrity record must
   describe every other sealed file exactly, without duplicate or missing rows.
3. Closes the ZIP and reads its actual members back. Names and member count must
   match the seal exactly. Directory, encrypted, link/special and unsupported
   compression entries refuse. Each stream is read in chunks of at most one MiB,
   within its host-observed size, and checked by length, SHA256 and ZIP CRC.
4. Rechecks staged files against the seal before replacing accepted artifacts.

Readback, corruption or staging drift failures retain previous accepted local
artifacts and remove only this operation's temporary ZIP/staging files. A successful
return identifies a local package whose observed archive bytes matched the seal;
it does not establish customer usefulness, native installation, a live offer,
payment or delivery. These cooperative observations do not provide an atomic
sandbox against a hostile filesystem writer or make two-path publication crash
atomic. No approval or external distribution boundary is expanded.
