# API overview
All protected routes use `Authorization: Bearer <JWT>`. JSON bodies unless noted.

## Public / student
- `GET /api/health`
- `GET /api/elections/active`
- `POST /api/student/register` `{school_id,password}`
- `POST /api/student/login` `{school_id,password}`
- `GET /api/student/me`
- `GET /api/student/participation/{election_id}`
- `POST /api/student/ballots/{election_id}` `{selections:[{position_id,candidate_id}]}`
- `GET /api/student/ballots/status/{receipt}`
- `GET /api/results/{election_id}` (published only)

## ELCOM
- `POST /api/admin/login` `{email,password}`
- `POST /api/admin/bootstrap` one-time local setup only; disable before public deployment
- `GET /api/admin/dashboard`
- `POST /api/admin/students/import` multipart `file` (CSV)
- `GET /api/admin/students?q=&department=`
- `POST /api/admin/elections` `{title,positions:[...],voting_opens,voting_closes}`
- `POST /api/admin/elections/{id}/status` `{status}`
- `GET /api/admin/candidates/lookup?school_id=&election_id=` step 1: returns the registered student and any existing candidacies, or 404 if the ID is not on the voter register
- `POST /api/admin/candidates` `{school_id,position_id,manifesto}`
- `PATCH /api/admin/candidates/{id}` `{position_id?,manifesto?}` (an approved candidate returns to `pending_review` after changes)
- `POST /api/admin/candidates/{id}/review` `{status:approved|rejected,note}`
- `GET /api/admin/monitor/{election_id}`
- `GET /api/admin/results/{election_id}`
- `POST /api/admin/results/{election_id}/approve` `{action:verify|publish,note}`
- `GET /api/admin/audit`

## Election status transitions
`upcoming -> ready -> voting_ongoing -> voting_suspended -> voting_ongoing -> voting_closed -> results_pending_verification -> results_published`. A direct `voting_ongoing -> voting_closed` transition is also supported. Invalid transitions are rejected.

## Notes
The frontend is not the security boundary. The API validates election status, time, voter eligibility, candidate approval and duplicate voting. Candidate photo upload, student/admin password recovery, 2FA, support ticket creation, full election configuration editing and a full role-permission administration UI are not yet implemented. The student-facing receipt does not reveal selections.

## ELCOM student dashboard updates

- `POST /api/admin/announcements` — authenticated ELCOM super admin, chairman, secretary or election officer publishes an update. JSON body: `{"title":"Election timetable","body":"Voting opens at 9 AM."}`. The post is immediately visible to authenticated students.
- `GET /api/admin/announcements` — authorized ELCOM staff can review the latest 100 posts (auditor is read-only).
- `GET /api/student/announcements` — authenticated students receive the latest 30 ELCOM posts for the dashboard.

Every post records its author and creation time and creates an audit event. Students have read-only access; no student endpoint can create, edit or delete announcements. This implementation intentionally provides no delete/edit UI so published official notices remain visible as a record. Corrections should be issued as a new follow-up announcement.

## Election timer, results PDF and admin management
- `POST /api/admin/elections/{id}/start` `{duration_minutes}` (super admin/chairman) opens voting now; auto-closes at zero.
- `POST /api/admin/elections/{id}/extend` `{minutes}`
- `GET /api/elections/active` now includes `server_time` and `seconds_remaining`.
- `GET /api/admin/results/{id}` returns grouped `positions` (winners/ties/abstentions) once voting is closed.
- `GET /api/admin/results/{id}/pdf` downloads the results PDF.
- `PATCH /api/admin/admins/{id}` `{role?,active?}`; `POST /api/admin/admins/new-term` `{confirm:true}`; `POST /api/admin/admins/transfer` `{admin_id,keep_access?}`; `POST /api/admin/invites/bulk` `{emails,role}` (super admin only).
