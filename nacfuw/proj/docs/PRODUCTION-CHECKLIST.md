# Production readiness and independent review checklist

This project is not ready for a live contested election until each item is completed and signed off.

## High-priority engineering gaps
- [ ] Replace development bootstrap endpoint with a one-time offline provisioning command; remove public bootstrap route.
- [ ] Implement controlled student/admin password recovery, email/OTP verification, recovery audit and session revocation.
- [ ] Implement optional TOTP/WebAuthn 2FA for ELCOM accounts.
- [ ] Implement candidate photo/document upload with MIME sniffing, malware scanning, image re-encoding, size limits and private object storage.
- [ ] Implement candidate application portal and complete ELCOM review UI, including controlled correction workflow.
- [ ] Implement XLSX import, validation preview, duplicate report and rollback.
- [ ] Implement complete role/permission matrix, administrator provisioning UI and least-privilege checks for every endpoint.
- [ ] Add rate-limit persistence, CSRF protection if cookie auth is used, secure headers, TLS, secret rotation and production logging redaction.
- [ ] Add database row/table privileges and apply append-only triggers from `ballot-integrity.sql` using a migration owner distinct from the app user.
- [ ] Make result publication require independent verification approval from the configured auditor/chair workflow; enforce distinct-person approvals where required.
- [ ] Add election configuration locking, immutable election snapshots, signed tally manifests and documented recount procedure.
- [ ] Add invalid-ballot quarantine/reconciliation workflow; current API rejects malformed submissions before acceptance and therefore reports zero invalid accepted ballots.
- [ ] Add department/level aggregate monitoring and exportable turnout reports with small-cell privacy protections.
- [ ] Add announcements, FAQs, contact management, support ticket workflow and official election timetable management.
- [ ] Add idempotent ballot submission recovery for client timeout; receipt lookup currently allows checking accepted status if the receipt was received.
- [ ] Add robust transaction isolation/retry tests under PostgreSQL concurrent load.
- [ ] Add backup encryption, off-site backups, restore drills, disaster recovery objectives and retention schedule.

## Election privacy / integrity review
- [ ] Conduct a threat model with election officials, student representatives and independent security reviewers.
- [ ] Review whether participation/ballot write timing, shared database snapshots, transaction logs, backups, app traces or receipt issuance can correlate a student with a ballot.
- [ ] Consider a cryptographic anonymous credential / blind-signature or independently reviewed verifiable voting protocol if strong unlinkability is required. The current split-table model is not a formal end-to-end verifiable voting protocol.
- [ ] Independently verify tally reproducibility, candidate/position eligibility and ballot reconciliation.
- [ ] Penetration test authentication, authorization, injection, file upload, concurrency, denial-of-service and privilege escalation.
- [ ] Conduct accessibility testing (WCAG 2.2 AA), low-end Android testing, slow-network testing and usability testing.
- [ ] Run a mock election and publish an incident response, recount and dispute resolution procedure.
