from datetime import datetime, timezone
from . import db

class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.String(40), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(180), nullable=False)
    department = db.Column(db.String(120), nullable=False)
    level = db.Column(db.String(30), nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    account = db.relationship('StudentAccount', backref='student', uselist=False)

class StudentAccount(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    is_active = db.Column(db.Boolean, default=True, nullable=False)

class Admin(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(40), nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

class Election(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    status = db.Column(db.String(40), default='upcoming', nullable=False)
    registration_opens = db.Column(db.DateTime(timezone=True))
    registration_closes = db.Column(db.DateTime(timezone=True))
    voting_opens = db.Column(db.DateTime(timezone=True))
    voting_closes = db.Column(db.DateTime(timezone=True))
    results_published_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    positions = db.relationship('Position', backref='election', cascade='all, delete-orphan')

class Position(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False)
    title = db.Column(db.String(120), nullable=False)
    display_order = db.Column(db.Integer, default=0)
    allow_abstention = db.Column(db.Boolean, default=True, nullable=False)

class Candidate(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False)
    position_id = db.Column(db.Integer, db.ForeignKey('position.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    manifesto = db.Column(db.Text, nullable=False)
    photo_path = db.Column(db.String(255))
    status = db.Column(db.String(30), default='pending_review', nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    reviewed_by = db.Column(db.Integer, db.ForeignKey('admin.id'))
    reviewed_at = db.Column(db.DateTime(timezone=True))
    student = db.relationship('Student')
    position = db.relationship('Position')

# Ballot rows deliberately contain no voter/student foreign key.
class Ballot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False, index=True)
    receipt_code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    accepted_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    selections = db.relationship('BallotSelection', backref='ballot', cascade='all, delete-orphan')

class BallotSelection(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ballot_id = db.Column(db.Integer, db.ForeignKey('ballot.id'), nullable=False, index=True)
    position_id = db.Column(db.Integer, db.ForeignKey('position.id'), nullable=False)
    candidate_id = db.Column(db.Integer, db.ForeignKey('candidate.id'), nullable=False)
    __table_args__ = (db.UniqueConstraint('ballot_id', 'position_id', name='uq_ballot_position'),)

# This table records only that a student used their entitlement, never their ballot id.
class Participation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('student.id'), nullable=False)
    voted_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    __table_args__ = (db.UniqueConstraint('election_id', 'student_id', name='uq_election_voter'),)

class Announcement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'))
    title = db.Column(db.String(180), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey('admin.id'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    author = db.relationship('Admin')

class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor_type = db.Column(db.String(20), nullable=False)
    actor_id = db.Column(db.Integer)
    action = db.Column(db.String(100), nullable=False)
    target_type = db.Column(db.String(60))
    target_id = db.Column(db.Integer)
    details = db.Column(db.JSON, default=dict)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

class ResultApproval(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    election_id = db.Column(db.Integer, db.ForeignKey('election.id'), nullable=False)
    admin_id = db.Column(db.Integer, db.ForeignKey('admin.id'), nullable=False)
    action = db.Column(db.String(30), nullable=False)
    note = db.Column(db.Text)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AdminInvite(db.Model):
    """One-time, expiring invitation for a new ELCOM admin. Only a hash of the link token is stored."""
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(180), nullable=False, index=True)
    role = db.Column(db.String(40), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    invited_by = db.Column(db.Integer, db.ForeignKey('admin.id'), nullable=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True))
    revoked_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    inviter = db.relationship('Admin')


class AppSetting(db.Model):
    """Small key/value store. Holds the auto-generated secret keys so no one has to invent them."""
    key = db.Column(db.String(60), primary_key=True)
    value = db.Column(db.Text, nullable=False)

class CandidatePhoto(db.Model):
    """Photos live in the database so they survive restarts and redeploys on free hosting."""
    id = db.Column(db.Integer, primary_key=True)
    candidate_id = db.Column(db.Integer, db.ForeignKey('candidate.id'), unique=True, nullable=False)
    mime = db.Column(db.String(40), nullable=False)
    data = db.Column(db.LargeBinary, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    candidate = db.relationship('Candidate', backref=db.backref('photo_row', uselist=False, cascade='all, delete-orphan'))
