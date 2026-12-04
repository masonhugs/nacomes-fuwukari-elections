import csv, io, os, re, hashlib, secrets, uuid
from datetime import timedelta
from datetime import datetime, timezone
from functools import wraps
from flask import Blueprint, request, jsonify, current_app, send_from_directory, send_file
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from . import db, limiter
from .models import CandidatePhoto, Student, StudentAccount, Admin, Election, Position, Candidate, Ballot, BallotSelection, Participation, Announcement, AuditLog, ResultApproval, AdminInvite

api = Blueprint('api', __name__)
ph = PasswordHasher()
ROLES = {'super_admin','chairman','secretary','officer','results_officer','auditor'}
ADMIN_PASSWORD_MIN = 6      # minimum length for ELCOM admin passwords
INVITE_HOURS = 48           # how long an invite link stays valid
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')

def now(): return datetime.now(timezone.utc)
def aware(dt): return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)
def token(kind, ident, role=None):
    return jwt.encode({'sub':str(ident),'kind':kind,'role':role,'exp':int(now().timestamp())+60*60*8}, current_app.config['JWT_SECRET'], algorithm='HS256')
def auth(required_kind=None, roles=None):
    def deco(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            raw=request.headers.get('Authorization','').removeprefix('Bearer ').strip()
            try: data=jwt.decode(raw,current_app.config['JWT_SECRET'],algorithms=['HS256'])
            except Exception: return jsonify(error='Authentication required'),401
            if required_kind and data.get('kind') != required_kind: return jsonify(error='Wrong portal credentials'),403
            if data.get('kind')=='admin':
                # Check the database on every request so removing an admin or changing a role takes effect immediately.
                adm=db.session.get(Admin,int(data['sub']))
                if not adm or not adm.active: return jsonify(error='This admin account has been deactivated'),401
                data['role']=adm.role
            if roles and data.get('role') not in roles: return jsonify(error='Insufficient permission'),403
            request.identity=data
            return fn(*args, **kwargs)
        return wrapped
    return deco

def audit(actor_type, actor_id, action, target_type=None, target_id=None, details=None):
    db.session.add(AuditLog(actor_type=actor_type,actor_id=actor_id,action=action,target_type=target_type,target_id=target_id,details=details or {}))
def student_json(s): return {'id':s.id,'school_id':s.school_id,'full_name':s.full_name,'department':s.department,'level':s.level,'active':s.active,'has_account':s.account is not None}
def candidate_json(c):
    s=c.student
    return {'id':c.id,'full_name':s.full_name,'school_id':s.school_id,'department':s.department,'level':s.level,'position':c.position.title,'position_id':c.position_id,'manifesto':c.manifesto,'photo_url':('/photos/%d?v=%d'%(c.id,int(aware(c.photo_row.updated_at).timestamp()))) if c.photo_row else (('/uploads/'+os.path.basename(c.photo_path)) if c.photo_path else None),'status':c.status}
def current_student(): return Student.query.get(int(request.identity['sub']))
def current_admin(): return Admin.query.get(int(request.identity['sub']))
def election_or_404(eid):
    e=Election.query.get(eid)
    if not e: return None
    return e


OPEN_STATES={'voting_ongoing','voting_suspended'}
def sync_elections():
    """Close any election whose countdown has finished. Safe to call often and from several workers at once."""
    changed=False
    for e in Election.query.filter(Election.status.in_(list(OPEN_STATES))).all():
        closes=aware(e.voting_closes)
        if closes and closes<=now():
            if Election.query.filter(Election.id==e.id,Election.status.in_(list(OPEN_STATES))).update({'status':'voting_closed'},synchronize_session=False):
                audit('system',None,'election_auto_closed','election',e.id,{'closed_at':closes.isoformat()}); changed=True
    if changed: db.session.commit()
    return changed

@api.before_request
def _auto_close_expired():
    try: sync_elections()
    except Exception: db.session.rollback()

def election_json(e,with_positions=False):
    closes=aware(e.voting_closes); remaining=max(int((closes-now()).total_seconds()),0) if closes and e.status in OPEN_STATES else None
    out={'id':e.id,'title':e.title,'status':e.status,'voting_opens':aware(e.voting_opens).isoformat() if e.voting_opens else None,'voting_closes':closes.isoformat() if closes else None,'server_time':now().isoformat(),'seconds_remaining':remaining}
    return out

@api.post('/student/register')
@limiter.limit('5 per hour')
def student_register():
    d=request.get_json() or {}; sid=(d.get('school_id') or '').strip(); password=d.get('password') or ''
    s=Student.query.filter_by(school_id=sid,active=True).first()
    if not s: return jsonify(error='Student ID is not on the approved register'),404
    if s.account: return jsonify(error='This student ID already has an account'),409
    if len(password)<10: return jsonify(error='Password must be at least 10 characters'),400
    account=StudentAccount(student_id=s.id,password_hash=ph.hash(password))
    db.session.add(account); audit('student',s.id,'student_account_created','student',s.id)
    db.session.commit()
    return jsonify(message='Account created',student=student_json(s)),201

@api.post('/student/login')
@limiter.limit('10 per 15 minutes')
def student_login():
    d=request.get_json() or {}; s=Student.query.filter_by(school_id=(d.get('school_id') or '').strip()).first()
    if not s or not s.account or not s.account.is_active or not s.active: return jsonify(error='Invalid credentials or inactive account'),401
    try: ph.verify(s.account.password_hash,d.get('password') or '')
    except VerifyMismatchError: return jsonify(error='Invalid credentials'),401
    audit('student',s.id,'student_login'); db.session.commit()
    return jsonify(token=token('student',s.id),student=student_json(s))

@api.get('/student/me')
@auth('student')
def student_me():
    s=current_student()
    if not s: return jsonify(error='Account not found'),404
    return jsonify(student=student_json(s))

@api.get('/elections/active')
def active_election():
    e=Election.query.order_by(Election.id.desc()).first()
    if not e: return jsonify(election=None)
    positions=[]
    for p in sorted(e.positions,key=lambda x:x.display_order):
        positions.append({'id':p.id,'title':p.title,'allow_abstention':p.allow_abstention,'candidates':[candidate_json(c) for c in Candidate.query.filter_by(position_id=p.id,status='approved').all()]})
    info=election_json(e); info['positions']=positions
    return jsonify(election=info)

@api.get('/student/participation/<int:election_id>')
@auth('student')
def student_participation(election_id):
    used=Participation.query.filter_by(election_id=election_id,student_id=int(request.identity['sub'])).first() is not None
    return jsonify(has_voted=used)

@api.post('/student/ballots/<int:election_id>')
@auth('student')
@limiter.limit('10 per hour')
def submit_ballot(election_id):
    e=election_or_404(election_id); s=current_student(); d=request.get_json() or {}
    if not e or e.status!='voting_ongoing': return jsonify(error='Voting is not open'),403
    opens,closes=aware(e.voting_opens),aware(e.voting_closes)
    if (opens and now()<opens) or (closes and now()>closes): return jsonify(error='Outside voting window'),403
    if not s or not s.active or not s.account or not s.account.is_active: return jsonify(error='Not eligible'),403
    selections=d.get('selections')
    if not isinstance(selections,list): return jsonify(error='Selections must be a list'),400
    positions={p.id:p for p in e.positions}; seen=set(); normalized=[]
    for item in selections:
        try: pid=int(item['position_id']); cid=int(item['candidate_id'])
        except Exception: return jsonify(error='Malformed selection'),400
        if pid not in positions or pid in seen: return jsonify(error='Invalid or duplicate position'),400
        c=Candidate.query.filter_by(id=cid,position_id=pid,election_id=e.id,status='approved').first()
        if not c: return jsonify(error='Candidate is not approved for this position'),400
        seen.add(pid); normalized.append((pid,cid))
    required=[p for p in e.positions if not p.allow_abstention]
    if any(p.id not in seen for p in required): return jsonify(error='A required position has not been selected'),400
    if any(p.id not in seen for p in e.positions if not p.allow_abstention): return jsonify(error='Abstention is not allowed for a position'),400
    # SERIALIZABLE/unique constraints are essential: no voter id is stored on Ballot.
    try:
        with db.session.begin_nested():
            db.session.add(Participation(election_id=e.id,student_id=s.id))
            ballot=Ballot(election_id=e.id,receipt_code='EVT-'+uuid.uuid4().hex[:12].upper())
            db.session.add(ballot); db.session.flush()
            for pid,cid in normalized: db.session.add(BallotSelection(ballot_id=ballot.id,position_id=pid,candidate_id=cid))
            audit('system',None,'anonymous_ballot_accepted','ballot',ballot.id,{'election_id':e.id,'selection_count':len(normalized)})
        db.session.commit()
    except IntegrityError:
        db.session.rollback(); return jsonify(error='A ballot has already been accepted for this student'),409
    return jsonify(message='Ballot accepted',receipt_code=ballot.receipt_code,accepted_at=ballot.accepted_at.isoformat()),201

@api.get('/student/ballots/status/<receipt>')
def ballot_status(receipt):
    b=Ballot.query.filter_by(receipt_code=receipt).first()
    return (jsonify(status='accepted',receipt_code=b.receipt_code,accepted_at=b.accepted_at.isoformat()) if b else (jsonify(status='not_found'),404))

@api.post('/admin/login')
@limiter.limit('10 per 15 minutes')
def admin_login():
    d=request.get_json() or {}; a=Admin.query.filter_by(email=(d.get('email') or '').lower().strip(),active=True).first()
    if not a: return jsonify(error='Invalid credentials'),401
    try: ph.verify(a.password_hash,d.get('password') or '')
    except VerifyMismatchError: return jsonify(error='Invalid credentials'),401
    audit('admin',a.id,'admin_login'); db.session.commit()
    return jsonify(token=token('admin',a.id,a.role),admin={'email':a.email,'role':a.role})

@api.get('/admin/setup-status')
def setup_status(): return jsonify(needs_setup=Admin.query.count()==0)

@api.post('/admin/bootstrap')
@limiter.limit('10 per hour')
def bootstrap_admin():
    # Run only once in a trusted deployment shell; endpoint disabled after first admin exists.
    if Admin.query.count(): return jsonify(error='Bootstrap is closed'),403
    d=request.get_json() or {}; email=(d.get('email') or '').lower().strip(); password=d.get('password') or ''
    if not EMAIL_RE.match(email): return jsonify(error='A valid email address is required'),400
    if len(password)<ADMIN_PASSWORD_MIN: return jsonify(error=f'Password must be at least {ADMIN_PASSWORD_MIN} characters'),400
    a=Admin(email=email,password_hash=ph.hash(password),role='super_admin'); db.session.add(a); db.session.commit()
    return jsonify(message='Initial super admin created. Invite other admins from the Admins page.'),201

# ---------- Admin invitations (super admin invites; invitee sets email-bound password via one-time link) ----------
def _hash_token(t): return hashlib.sha256(t.encode()).hexdigest()
def _invite_status(i):
    if i.used_at: return 'accepted'
    if i.revoked_at: return 'revoked'
    if aware(i.expires_at)<now(): return 'expired'
    return 'pending'
def _invite_json(i): return {'id':i.id,'email':i.email,'role':i.role,'status':_invite_status(i),'expires_at':aware(i.expires_at).isoformat(),'created_at':aware(i.created_at).isoformat(),'invited_by':i.inviter.email if i.inviter else None}
def _find_invite(raw):
    i=AdminInvite.query.filter_by(token_hash=_hash_token(raw or '')).first() if raw else None
    return i if i and _invite_status(i)=='pending' else None
INVALID_INVITE='This invitation link is invalid, expired or already used. Ask a super admin for a new one.'

def _admin_json(a,me): return {'id':a.id,'email':a.email,'role':a.role,'active':a.active,'is_self':a.id==me,'created_at':aware(a.created_at).isoformat()}
def _active_supers(exclude_id=None): return Admin.query.filter(Admin.role=='super_admin',Admin.active==True,Admin.id!=(exclude_id or 0)).count()

@api.get('/admin/admins')
@auth('admin',roles={'super_admin'})
def list_admins():
    me=int(request.identity['sub'])
    return jsonify(admins=[_admin_json(a,me) for a in Admin.query.order_by(Admin.active.desc(),Admin.created_at).all()])

@api.patch('/admin/admins/<int:aid>')
@auth('admin',roles={'super_admin'})
def update_admin(aid):
    """Change an admin's role, or deactivate / reactivate them. Deactivated admins are locked out immediately."""
    me=int(request.identity['sub']); a=Admin.query.get_or_404(aid); d=request.get_json() or {}
    new_role=d.get('role',a.role); new_active=d.get('active',a.active)
    if new_role not in ROLES: return jsonify(error='Choose a valid role'),400
    if not isinstance(new_active,bool): return jsonify(error='active must be true or false'),400
    if a.id==me and (new_role!=a.role or not new_active): return jsonify(error='You cannot demote or remove yourself. Use "Hand over super admin" instead.'),409
    losing_super=a.role=='super_admin' and a.active and (new_role!='super_admin' or not new_active)
    if losing_super and _active_supers(a.id)==0: return jsonify(error='There must always be at least one active super admin'),409
    changes={}
    if new_role!=a.role: changes['role']=[a.role,new_role]; a.role=new_role
    if new_active!=a.active: changes['active']=[a.active,new_active]; a.active=new_active
    if changes: audit('admin',me,'admin_updated','admin',a.id,{'email':a.email,**changes})
    db.session.commit()
    return jsonify(admin=_admin_json(a,me))

@api.post('/admin/admins/new-term')
@auth('admin',roles={'super_admin'})
def new_term():
    """Yearly changeover: deactivate every admin except you (and anyone listed in keep_ids) in one step."""
    me=int(request.identity['sub']); d=request.get_json() or {}
    if d.get('confirm') is not True: return jsonify(error='Confirmation required'),400
    keep={me,*[int(x) for x in d.get('keep_ids',[]) if str(x).isdigit()]}
    removed=[]
    for a in Admin.query.filter_by(active=True).all():
        if a.id in keep: continue
        a.active=False; removed.append(a.email)
    audit('admin',me,'admin_new_term','admin',None,{'deactivated':removed}); db.session.commit()
    return jsonify(deactivated=removed,count=len(removed))

@api.post('/admin/admins/transfer')
@auth('admin',roles={'super_admin'})
def transfer_super_admin():
    """Hand the super admin role to another admin. The outgoing super admin is deactivated unless keep_access is true (then becomes chairman)."""
    me=int(request.identity['sub']); d=request.get_json() or {}
    target=Admin.query.get(d.get('admin_id'))
    if not target or target.id==me: return jsonify(error='Choose a different admin to hand over to'),400
    target.role='super_admin'; target.active=True
    old=Admin.query.get(me)
    if d.get('keep_access'): old.role='chairman'
    else: old.active=False
    audit('admin',me,'super_admin_transferred','admin',target.id,{'from':old.email,'to':target.email,'kept_access':bool(d.get('keep_access'))}); db.session.commit()
    return jsonify(message='Super admin role transferred to '+target.email,logged_out=not d.get('keep_access'))

@api.get('/admin/invites')
@auth('admin',roles={'super_admin'})
def list_invites():
    return jsonify(invites=[_invite_json(i) for i in AdminInvite.query.order_by(AdminInvite.created_at.desc()).limit(100).all()],roles=sorted(ROLES))

def _issue_invite(email,role,inviter_id):
    """Returns (invite, url, error)."""
    email=(email or '').lower().strip()
    if not EMAIL_RE.match(email) or len(email)>180: return None,None,'Enter a valid email address'
    if role not in ROLES: return None,None,'Choose a valid role'
    if Admin.query.filter_by(email=email).first(): return None,None,'An admin with this email already exists'
    for old in AdminInvite.query.filter_by(email=email,used_at=None,revoked_at=None).all(): old.revoked_at=now()   # only the newest link works
    raw=secrets.token_urlsafe(32)
    inv=AdminInvite(email=email,role=role,token_hash=_hash_token(raw),invited_by=inviter_id,expires_at=now()+timedelta(hours=INVITE_HOURS))
    db.session.add(inv); db.session.flush()
    audit('admin',inviter_id,'admin_invited','admin_invite',inv.id,{'email':email,'role':role})
    base=(os.getenv('FRONTEND_URL') or request.host_url).rstrip('/')
    return inv,f'{base}/?invite={raw}',None

@api.post('/admin/invites')
@auth('admin',roles={'super_admin'})
@limiter.limit('30 per hour')
def create_invite():
    d=request.get_json() or {}
    inv,url,err=_issue_invite(d.get('email'),d.get('role') or 'officer',int(request.identity['sub']))
    if err: db.session.rollback(); return jsonify(error=err),(409 if 'exists' in err else 400)
    db.session.commit()
    return jsonify(invite=_invite_json(inv),invite_url=url),201

@api.post('/admin/invites/bulk')
@auth('admin',roles={'super_admin'})
@limiter.limit('10 per hour')
def create_invites_bulk():
    """Invite a whole new committee at once: one role, many emails."""
    d=request.get_json() or {}; role=d.get('role') or 'officer'; raw=d.get('emails') or []
    if isinstance(raw,str): raw=re.split(r'[\s,;]+',raw)
    emails=[]; [emails.append(x.lower().strip()) for x in raw if x and x.strip() and x.lower().strip() not in emails]
    if not emails: return jsonify(error='Enter at least one email address'),400
    if len(emails)>50: return jsonify(error='At most 50 invitations at a time'),400
    out=[]
    for em in emails:
        inv,url,err=_issue_invite(em,role,int(request.identity['sub']))
        out.append({'email':em,'error':err} if err else {'email':em,'invite_url':url,'invite':_invite_json(inv)})
    db.session.commit()
    return jsonify(results=out),201

@api.delete('/admin/invites/<int:iid>')
@auth('admin',roles={'super_admin'})
def revoke_invite(iid):
    inv=AdminInvite.query.get_or_404(iid)
    if _invite_status(inv)!='pending': return jsonify(error='Only pending invitations can be revoked'),409
    inv.revoked_at=now(); audit('admin',int(request.identity['sub']),'admin_invite_revoked','admin_invite',inv.id,{'email':inv.email}); db.session.commit()
    return jsonify(invite=_invite_json(inv))

@api.get('/admin/invite/<raw>')
@limiter.limit('60 per hour')
def check_invite(raw):
    inv=_find_invite(raw)
    if not inv: return jsonify(error=INVALID_INVITE),404
    return jsonify(email=inv.email,role=inv.role,expires_at=aware(inv.expires_at).isoformat())

@api.post('/admin/invite/accept')
@limiter.limit('10 per hour')
def accept_invite():
    d=request.get_json() or {}; inv=_find_invite(d.get('token')); password=d.get('password') or ''
    if not inv: return jsonify(error=INVALID_INVITE),404
    if len(password)<ADMIN_PASSWORD_MIN: return jsonify(error=f'Password must be at least {ADMIN_PASSWORD_MIN} characters'),400
    if len(password)>128: return jsonify(error='Password is too long'),400
    if Admin.query.filter_by(email=inv.email).first(): return jsonify(error='An admin with this email already exists'),409
    # Claim the invite atomically so a link can only ever create one account.
    claimed=AdminInvite.query.filter_by(id=inv.id,used_at=None,revoked_at=None).update({'used_at':now()})
    if claimed!=1: db.session.rollback(); return jsonify(error=INVALID_INVITE),404
    a=Admin(email=inv.email,password_hash=ph.hash(password),role=inv.role); db.session.add(a)
    try: db.session.flush()
    except IntegrityError: db.session.rollback(); return jsonify(error='An admin with this email already exists'),409
    audit('admin',a.id,'admin_invite_accepted','admin_invite',inv.id,{'email':inv.email,'role':inv.role}); db.session.commit()
    return jsonify(message='Admin account created. You can now log in.',admin={'email':a.email,'role':a.role}),201

@api.get('/student/announcements')
@auth('student')
def student_announcements():
    # Students can read ELCOM notices, but cannot create or alter them.
    rows = Announcement.query.order_by(Announcement.created_at.desc()).limit(30).all()
    return jsonify(announcements=[{
        'id': a.id, 'title': a.title, 'body': a.body,
        'created_at': a.created_at.isoformat(),
        'author': a.author.email if a.author else 'ELCOM'
    } for a in rows])

@api.get('/admin/announcements')
@auth('admin',{'super_admin','chairman','secretary','officer','results_officer','auditor'})
def admin_announcements():
    rows = Announcement.query.order_by(Announcement.created_at.desc()).limit(100).all()
    return jsonify(announcements=[{
        'id': a.id, 'title': a.title, 'body': a.body,
        'created_at': a.created_at.isoformat(),
        'author': a.author.email if a.author else 'ELCOM'
    } for a in rows])

@api.post('/admin/announcements')
@auth('admin',{'super_admin','chairman','secretary','officer'})
@limiter.limit('20 per hour')
def create_announcement():
    d = request.get_json() or {}
    title = (d.get('title') or '').strip()
    body = (d.get('body') or '').strip()
    if not title or not body:
        return jsonify(error='Both an update title and message are required'), 400
    if len(title) > 180 or len(body) > 10000:
        return jsonify(error='Title or message is too long'), 400
    election_id = d.get('election_id')
    if election_id is not None and not election_or_404(int(election_id)):
        return jsonify(error='Election not found'), 404
    row = Announcement(title=title, body=body, election_id=election_id,
                       created_by=int(request.identity['sub']))
    db.session.add(row)
    audit('admin', int(request.identity['sub']), 'announcement_posted',
          'announcement', details={'title': title, 'election_id': election_id})
    db.session.commit()
    return jsonify(message='Update published to the student dashboard', announcement={
        'id': row.id, 'title': row.title, 'body': row.body,
        'created_at': row.created_at.isoformat(), 'author': current_admin().email
    }), 201

@api.get('/admin/dashboard')
@auth('admin',ROLES)
def admin_dashboard():
    eid=request.args.get('election_id',type=int); e=Election.query.get(eid) if eid else Election.query.order_by(Election.id.desc()).first()
    students=Student.query.filter_by(active=True).count(); accounts=StudentAccount.query.filter_by(is_active=True).count()
    voted=Participation.query.filter_by(election_id=e.id).count() if e else 0
    ballots=Ballot.query.filter_by(election_id=e.id).count() if e else 0
    return jsonify(total_students=students,activated_accounts=accounts,eligible_voters=students,voted=voted,not_voted=max(students-voted,0),valid_ballots=ballots,invalid_ballots=0,turnout=round(voted/students*100,2) if students else 0,election={'id':e.id,'title':e.title,'status':e.status} if e else None,candidates=Candidate.query.filter_by(election_id=e.id).count() if e else 0)

FIELD_ALIASES={'school_id':{'schoolid','schoolidnumber','studentid','studentidnumber','matricnumber','matricno','matric','regno','registrationnumber','id'},
               'full_name':{'fullname','name','studentname','fullnames'},'department':{'department','dept','departmentname'},'level':{'level','academiclevel','year','class'}}
def _cell(v):
    if v is None: return ''
    if isinstance(v,float) and v.is_integer(): v=int(v)
    return str(v).strip()
def _read_register(f):
    """Parse a .csv or .xlsx upload into a list of {school_id, full_name, department, level, } rows. Returns (rows, total_rows_seen)."""
    name=(f.filename or '').lower(); data=f.stream.read(); raw=[]
    if name.endswith('.csv'):
        raw=[list(r) for r in csv.reader(io.StringIO(data.decode('utf-8-sig')))]
    elif name.endswith(('.xlsx','.xlsm')):
        from openpyxl import load_workbook
        wb=load_workbook(io.BytesIO(data),read_only=True,data_only=True)
        raw=[[_cell(c) for c in row] for row in wb.active.iter_rows(values_only=True)]
    else: raise ValueError('Upload an Excel (.xlsx) or CSV file')
    raw=[r for r in raw if any(_cell(c) for c in r)]
    if len(raw)>20001: raise ValueError('File is too large (max 20,000 students per upload)')
    if not raw: raise ValueError('The file is empty')
    keys=[re.sub(r'[^a-z0-9]','',_cell(h).lower()) for h in raw[0]]; col={}
    for field,names in FIELD_ALIASES.items():
        for i,k in enumerate(keys):
            if k in names and field not in col: col[field]=i
    missing=[f for f in FIELD_ALIASES if f not in col]
    if missing: raise ValueError('Missing column(s): '+', '.join(missing)+'. The first row must contain: school_id, full_name, department, level')
    rows=[{f:(_cell(r[i]) if i<len(r) else '') for f,i in col.items()} for r in raw[1:]]
    return rows,len(rows)

@api.post('/admin/students/import')
@auth('admin',{'super_admin','secretary'})
def import_students():
    f=request.files.get('file')
    if not f: return jsonify(error='Choose an Excel (.xlsx) or CSV file to upload'),400
    try: rows,total=_read_register(f)
    except ValueError as ex: return jsonify(error=str(ex)),400
    except Exception: return jsonify(error='Could not read the file. Use .xlsx or UTF-8 .csv with a header row.'),400
    existing={x.school_id:x for x in Student.query.all()}; created=updated=skipped=0
    for r in rows:
        if not all(r.values()): skipped+=1; continue
        s=existing.get(r['school_id'])
        if s: s.full_name=r['full_name']; s.department=r['department']; s.level=r['level']; updated+=1
        else:
            s=Student(**r); db.session.add(s); existing[r['school_id']]=s; created+=1
    audit('admin',int(request.identity['sub']),'student_register_import',details={'created':created,'updated':updated,'skipped':skipped,'file':f.filename[:100]})
    db.session.commit(); return jsonify(created=created,updated=updated,skipped=skipped,rows=total)

@api.post('/admin/students/<int:sid>/reset-account')
@auth('admin',{'super_admin','secretary'})
def reset_student_account(sid):
    """For a student who forgot their password: removes the account so they can register again. Voting history is untouched, so they still cannot vote twice."""
    st=Student.query.get_or_404(sid)
    if not st.account: return jsonify(error='This student has no account to reset'),409
    db.session.delete(st.account); audit('admin',int(request.identity['sub']),'student_account_reset','student',st.id); db.session.commit()
    return jsonify(message='Account reset. The student can register again with their School ID.')

@api.get('/admin/students')
@auth('admin',{'super_admin','secretary','officer','auditor'})
def list_students():
    q=Student.query
    if request.args.get('q'): q=q.filter((Student.full_name.ilike('%'+request.args['q']+'%'))|(Student.school_id.ilike('%'+request.args['q']+'%')))
    if request.args.get('department'): q=q.filter_by(department=request.args['department'])
    return jsonify(students=[student_json(s) for s in q.order_by(Student.full_name).limit(500).all()])

@api.post('/admin/elections')
@auth('admin',{'super_admin','chairman'})
def create_election():
    d=request.get_json() or {}; e=Election(title=d.get('title','').strip(),status='upcoming')
    if not e.title: return jsonify(error='Election title required'),400
    for key in ['registration_opens','registration_closes','voting_opens','voting_closes']:
        if d.get(key): setattr(e,key,datetime.fromisoformat(d[key].replace('Z','+00:00')))
    db.session.add(e); db.session.flush()
    for i,title in enumerate(d.get('positions',[])):
        db.session.add(Position(election_id=e.id,title=title,display_order=i,allow_abstention=True))
    audit('admin',int(request.identity['sub']),'election_created','election',e.id); db.session.commit()
    return jsonify(id=e.id,title=e.title,status=e.status),201

@api.post('/admin/elections/<int:eid>/status')
@auth('admin',{'super_admin','chairman'})
def set_election_status(eid):
    e=Election.query.get_or_404(eid); d=request.get_json() or {}; status=d.get('status')
    allowed={'ready','voting_ongoing','voting_suspended','voting_closed','results_pending_verification','results_published'}
    transitions={'upcoming':{'ready'},'ready':{'voting_ongoing'},'voting_ongoing':{'voting_suspended','voting_closed'},'voting_suspended':{'voting_ongoing','voting_closed'},'voting_closed':{'results_pending_verification'},'results_pending_verification':{'results_published'}}
    if status not in allowed or status not in transitions.get(e.status,set()): return jsonify(error='Invalid election status transition'),409
    if status=='voting_ongoing' and (not e.positions or any(not Candidate.query.filter_by(position_id=p.id,status='approved').first() for p in e.positions)):
        return jsonify(error='Every position must have at least one approved candidate'),409
    old=e.status; e.status=status
    if status=='voting_closed': e.voting_closes=now()
    audit('admin',int(request.identity['sub']),'election_status_changed','election',e.id,{'from':old,'to':status}); db.session.commit()
    return jsonify(status=e.status)

def _can_start(e):
    if not e.positions or any(not Candidate.query.filter_by(position_id=p.id,status='approved').first() for p in e.positions): return 'Every position must have at least one approved candidate'
    return None

@api.post('/admin/elections/<int:eid>/start')
@auth('admin',{'super_admin','chairman'})
def start_election(eid):
    """Open voting now for a set duration. The countdown starts immediately and the election closes by itself at zero."""
    e=Election.query.get_or_404(eid); d=request.get_json() or {}
    if e.status not in {'upcoming','ready'}: return jsonify(error='This election cannot be started from its current status'),409
    try: minutes=int(d.get('duration_minutes'))
    except (TypeError,ValueError): return jsonify(error='Enter the voting duration in minutes'),400
    if not 1<=minutes<=60*24*14: return jsonify(error='Duration must be between 1 minute and 14 days'),400
    err=_can_start(e)
    if err: return jsonify(error=err),409
    t=now(); e.voting_opens=t; e.voting_closes=t+timedelta(minutes=minutes); e.status='voting_ongoing'
    audit('admin',int(request.identity['sub']),'election_started','election',e.id,{'duration_minutes':minutes,'closes':e.voting_closes.isoformat()}); db.session.commit()
    return jsonify(election=election_json(e))

@api.post('/admin/elections/<int:eid>/extend')
@auth('admin',{'super_admin','chairman'})
def extend_election(eid):
    e=Election.query.get_or_404(eid); d=request.get_json() or {}
    if e.status not in OPEN_STATES: return jsonify(error='Only an open election can be extended'),409
    try: minutes=int(d.get('minutes'))
    except (TypeError,ValueError): return jsonify(error='Enter the extra minutes'),400
    if not 1<=minutes<=60*24: return jsonify(error='Extension must be between 1 minute and 24 hours'),400
    base=max(aware(e.voting_closes) or now(),now()); e.voting_closes=base+timedelta(minutes=minutes)
    audit('admin',int(request.identity['sub']),'election_extended','election',e.id,{'minutes':minutes,'closes':e.voting_closes.isoformat()}); db.session.commit()
    return jsonify(election=election_json(e))

@api.post('/admin/candidates')
@auth('admin',{'super_admin','secretary'})
def create_candidate():
    d=request.get_json() or {}; s=Student.query.filter_by(school_id=(d.get('school_id') or '').strip(),active=True).first(); p=Position.query.get(d.get('position_id'))
    if not s or not p: return jsonify(error='Candidate must match an active student and valid position'),400
    if p.election.status not in {'upcoming','ready'}: return jsonify(error='Candidate changes are closed'),403
    manifesto=(d.get('manifesto') or '').strip()
    if not manifesto: return jsonify(error='A short manifesto is required'),400
    if Candidate.query.filter_by(position_id=p.id,student_id=s.id).first(): return jsonify(error='This student is already a candidate for that position'),409
    c=Candidate(election_id=p.election_id,position_id=p.id,student_id=s.id,manifesto=manifesto,status='pending_review')
    db.session.add(c); db.session.flush(); audit('admin',int(request.identity['sub']),'candidate_created','candidate',c.id); db.session.commit()
    return jsonify(candidate=candidate_json(c)),201

@api.get('/admin/candidates/lookup')
@auth('admin',{'super_admin','secretary'})
def lookup_candidate_student():
    """Step 1 of adding/editing a candidate: the ID number must be on the voter register."""
    sid=(request.args.get('school_id') or '').strip(); eid=request.args.get('election_id',type=int)
    s=Student.query.filter_by(school_id=sid,active=True).first() if sid else None
    if not s: return jsonify(error='This ID number is not on the registered voter list'),404
    q=Candidate.query.filter_by(student_id=s.id)
    if eid: q=q.filter_by(election_id=eid)
    return jsonify(student={'school_id':s.school_id,'full_name':s.full_name,'department':s.department,'level':s.level},candidacies=[candidate_json(c) for c in q.order_by(Candidate.id).all()])

@api.patch('/admin/candidates/<int:cid>')
@auth('admin',{'super_admin','secretary'})
def update_candidate(cid):
    c=Candidate.query.get_or_404(cid); d=request.get_json() or {}
    if c.position.election.status not in {'upcoming','ready'}: return jsonify(error='Candidate changes are closed'),403
    changed={}
    if 'manifesto' in d:
        m=(d.get('manifesto') or '').strip()
        if not m: return jsonify(error='A short manifesto is required'),400
        if m!=c.manifesto: c.manifesto=m; changed['manifesto']=True
    if 'position_id' in d:
        p=Position.query.get(d.get('position_id'))
        if not p or p.election_id!=c.election_id: return jsonify(error='Choose a valid position for this election'),400
        if p.id!=c.position_id:
            if Candidate.query.filter_by(position_id=p.id,student_id=c.student_id).first(): return jsonify(error='This student is already a candidate for that position'),409
            c.position_id=p.id; changed['position']=True
    if changed and c.status=='approved': c.status='pending_review'; c.reviewed_by=None; c.reviewed_at=None   # edits to an approved candidate need re-approval
    audit('admin',int(request.identity['sub']),'candidate_updated','candidate',c.id,{'fields':sorted(changed)}); db.session.commit()
    return jsonify(candidate=candidate_json(c))

@api.get('/admin/candidates')
@auth('admin',ROLES)
def list_candidates():
    eid=request.args.get('election_id',type=int); q=Candidate.query
    if eid: q=q.filter_by(election_id=eid)
    return jsonify(candidates=[candidate_json(c) for c in q.order_by(Candidate.position_id,Candidate.id).all()])

@api.delete('/admin/candidates/<int:cid>')
@auth('admin',{'super_admin','secretary'})
def delete_candidate(cid):
    c=Candidate.query.get_or_404(cid)
    if c.position.election.status not in {'upcoming','ready'}: return jsonify(error='Candidates cannot be removed once voting has started'),403
    audit('admin',int(request.identity['sub']),'candidate_deleted','candidate',c.id,{'name':c.student.full_name}); db.session.delete(c); db.session.commit()
    return jsonify(message='Candidate removed')

@api.post('/admin/candidates/<int:cid>/photo')
@auth('admin',{'super_admin','secretary'})
def upload_candidate_photo(cid):
    c=Candidate.query.get_or_404(cid)
    if c.position.election.status not in {'upcoming','ready'}: return jsonify(error='Photos can only be changed before voting starts'),403
    f=request.files.get('photo'); data=f.read() if f else b''
    ext='jpg' if data[:3]==b'\xff\xd8\xff' else 'png' if data[:8]==b'\x89PNG\r\n\x1a\n' else 'webp' if data[:4]==b'RIFF' and data[8:12]==b'WEBP' else None
    if not ext: return jsonify(error='Upload a JPG, PNG or WEBP image'),400
    if len(data)>2*1024*1024: return jsonify(error='Photo must be smaller than 2 MB'),400
    mime={'jpg':'image/jpeg','png':'image/png','webp':'image/webp'}[ext]; row=c.photo_row
    if row: row.mime=mime; row.data=data; row.updated_at=now()
    else: db.session.add(CandidatePhoto(candidate_id=c.id,mime=mime,data=data))
    c.photo_path=None; audit('admin',int(request.identity['sub']),'candidate_photo_uploaded','candidate',c.id); db.session.commit()
    return jsonify(candidate=candidate_json(c))

@api.get('/admin/me')
@auth('admin',ROLES)
def admin_me():
    a=current_admin(); return jsonify(admin={'email':a.email,'role':a.role})

@api.post('/admin/candidates/<int:cid>/review')
@auth('admin',{'super_admin','chairman','secretary'})
def review_candidate(cid):
    c=Candidate.query.get_or_404(cid); d=request.get_json() or {}; status=d.get('status')
    if status not in {'approved','rejected'}: return jsonify(error='Status must be approved or rejected'),400
    if c.position.election.status not in {'upcoming','ready'}: return jsonify(error='Candidate review is closed'),403
    c.status=status; c.reviewed_by=int(request.identity['sub']); c.reviewed_at=now()
    audit('admin',c.reviewed_by,'candidate_'+status,'candidate',c.id,{'note':d.get('note','')}); db.session.commit()
    return jsonify(candidate=candidate_json(c))

@api.get('/admin/monitor/<int:eid>')
@auth('admin',ROLES)
def monitor(eid):
    e=Election.query.get_or_404(eid); total=Student.query.filter_by(active=True).count(); voted=Participation.query.filter_by(election_id=eid).count(); ballots=Ballot.query.filter_by(election_id=eid).count()
    # No live candidate totals are returned while voting is ongoing/suspended.
    return jsonify(election_status=e.status,registered=total,eligible=total,voted=voted,not_voted=max(total-voted,0),valid_ballots=ballots,invalid_ballots=0,turnout=round(voted/total*100,2) if total else 0,department_participation=[])

def tally(eid):
    rows=db.session.query(Candidate.id,Candidate.student_id,Student.full_name,Position.title,func.count(BallotSelection.id)).join(Student,Candidate.student_id==Student.id).join(Position,Candidate.position_id==Position.id).outerjoin(BallotSelection,BallotSelection.candidate_id==Candidate.id).filter(Candidate.election_id==eid,Candidate.status=='approved').group_by(Candidate.id,Candidate.student_id,Student.full_name,Position.title).all()
    return [{'candidate_id':r[0],'candidate_name':r[2],'position':r[3],'votes':r[4]} for r in rows]

def grouped_results(eid):
    e=Election.query.get(eid); ballots=Ballot.query.filter_by(election_id=eid).count()
    counts=dict(db.session.query(BallotSelection.candidate_id,func.count(BallotSelection.id)).join(Ballot,Ballot.id==BallotSelection.ballot_id).filter(Ballot.election_id==eid).group_by(BallotSelection.candidate_id).all())
    out=[]
    for p in sorted(e.positions,key=lambda x:x.display_order):
        cands=Candidate.query.filter_by(position_id=p.id,status='approved').all()
        rows=sorted([{'candidate_id':c.id,'name':c.student.full_name,'department':c.student.department,'votes':counts.get(c.id,0)} for c in cands],key=lambda r:(-r['votes'],r['name']))
        total=sum(r['votes'] for r in rows); top=rows[0]['votes'] if rows else 0
        for r in rows: r['percent']=round(r['votes']/total*100,1) if total else 0.0
        leaders=[r for r in rows if r['votes']==top and top>0]
        out.append({'position_id':p.id,'position':p.title,'candidates':rows,'total_votes':total,'abstentions':max(ballots-total,0),'status':('tie' if len(leaders)>1 else 'winner' if leaders else 'no_votes'),'winners':[r['candidate_id'] for r in leaders]})
    return out

def results_summary(eid):
    e=Election.query.get(eid); registered=Student.query.filter_by(active=True).count(); voted=Participation.query.filter_by(election_id=eid).count()
    return {'election':e.title,'election_id':eid,'status':e.status,'final':e.status=='results_published','registered':registered,'voted':voted,'turnout':round(voted/registered*100,2) if registered else 0,'valid_ballots':Ballot.query.filter_by(election_id=eid).count(),'voting_opens':aware(e.voting_opens).isoformat() if e.voting_opens else None,'voting_closes':aware(e.voting_closes).isoformat() if e.voting_closes else None}

CLOSED_STATES={'voting_closed','results_pending_verification','results_published'}

@api.get('/admin/results/<int:eid>')
@auth('admin',{'super_admin','chairman','results_officer','auditor'})
def admin_results(eid):
    e=Election.query.get_or_404(eid)
    if e.status not in CLOSED_STATES: return jsonify(error='Results are unavailable until voting closes'),403
    return jsonify(**results_summary(eid),valid_ballots_total=Ballot.query.filter_by(election_id=eid).count(),results=tally(eid),positions=grouped_results(eid))

def build_results_pdf(eid):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
    from xml.sax.saxutils import escape
    sm=results_summary(eid); groups=grouped_results(eid); ss=getSampleStyleSheet()
    navy=colors.HexColor('#071d43'); gold=colors.HexColor('#c9a227'); green=colors.HexColor('#e3f4e6')
    h1=ParagraphStyle('h1',parent=ss['Title'],textColor=navy,fontSize=20,spaceAfter=2); sub=ParagraphStyle('sub',parent=ss['Normal'],textColor=colors.grey,alignment=1,fontSize=9)
    h2=ParagraphStyle('h2',parent=ss['Heading2'],textColor=navy,spaceBefore=12,spaceAfter=4)
    def fmt(iso): return datetime.fromisoformat(iso).astimezone(timezone.utc).strftime('%d %b %Y, %H:%M UTC') if iso else '—'
    buf=io.BytesIO(); doc=SimpleDocTemplate(buf,pagesize=A4,leftMargin=18*mm,rightMargin=18*mm,topMargin=16*mm,bottomMargin=18*mm,title='Election Results - '+sm['election'])
    el=[Paragraph('NACOMES FUWUKARI ELECTIONS',h1),Paragraph(escape(sm['election']),ParagraphStyle('t',parent=ss['Heading2'],alignment=1,textColor=navy)),
        Paragraph('OFFICIAL RESULTS' if sm['final'] else 'PROVISIONAL RESULTS - pending ELCOM verification',ParagraphStyle('f',parent=sub,textColor=(colors.HexColor('#1b7f3b') if sm['final'] else colors.HexColor('#b45309')),fontSize=10)),Spacer(1,8)]
    info=[['Voting opened',fmt(sm['voting_opens']),'Voting closed',fmt(sm['voting_closes'])],['Registered voters',str(sm['registered']),'Voters who voted',str(sm['voted'])],['Turnout',f"{sm['turnout']}%",'Valid ballots',str(sm['valid_ballots'])]]
    t=Table(info,colWidths=[34*mm,50*mm,34*mm,50*mm]); t.setStyle(TableStyle([('FONTSIZE',(0,0),(-1,-1),9),('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('FONTNAME',(2,0),(2,-1),'Helvetica-Bold'),('GRID',(0,0),(-1,-1),0.4,colors.lightgrey),('BACKGROUND',(0,0),(0,-1),colors.whitesmoke),('BACKGROUND',(2,0),(2,-1),colors.whitesmoke)])); el.append(t)
    for g in groups:
        rows=[['#','Candidate','Department','Votes','%']]+[[str(i+1),r['name'],r['department'],str(r['votes']),f"{r['percent']}%"] for i,r in enumerate(g['candidates'])]
        tt=Table(rows,colWidths=[8*mm,60*mm,56*mm,22*mm,22*mm],repeatRows=1)
        st=[('BACKGROUND',(0,0),(-1,0),navy),('TEXTCOLOR',(0,0),(-1,0),colors.white),('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),('GRID',(0,0),(-1,-1),0.4,colors.lightgrey),('ALIGN',(3,0),(-1,-1),'RIGHT')]
        for i,r in enumerate(g['candidates'],start=1):
            if r['candidate_id'] in g['winners']: st+=[('BACKGROUND',(0,i),(-1,i),green),('FONTNAME',(0,i),(-1,i),'Helvetica-Bold')]
        tt.setStyle(TableStyle(st))
        verdict={'winner':'Winner: '+escape(next((r['name'] for r in g['candidates'] if r['candidate_id'] in g['winners']),'')),'tie':'TIE - '+escape(' / '.join(r['name'] for r in g['candidates'] if r['candidate_id'] in g['winners']))+' (ELCOM to decide per constitution)','no_votes':'No votes cast'}[g['status']]
        el.append(KeepTogether([Paragraph(escape(g['position']),h2),tt,Spacer(1,3),Paragraph(f"<b>{verdict}</b> &nbsp;|&nbsp; Votes cast: {g['total_votes']} &nbsp;|&nbsp; Abstained / no selection: {g['abstentions']}",ss['Normal'])]))
    def footer(c,d):
        c.saveState(); c.setFont('Helvetica',8); c.setFillColor(colors.grey)
        c.drawString(18*mm,10*mm,'Generated '+now().strftime('%d %b %Y, %H:%M UTC')+' - NACOMES FUWUKARI Elections'); c.drawRightString(A4[0]-18*mm,10*mm,'Page %d'%d.page); c.restoreState()
    doc.build(el,onFirstPage=footer,onLaterPages=footer); buf.seek(0); return buf,sm

@api.get('/admin/results/<int:eid>/pdf')
@auth('admin',{'super_admin','chairman','results_officer','auditor'})
def admin_results_pdf(eid):
    e=Election.query.get_or_404(eid)
    if e.status not in CLOSED_STATES: return jsonify(error='Results are unavailable until voting closes'),403
    buf,sm=build_results_pdf(eid); audit('admin',int(request.identity['sub']),'results_pdf_downloaded','election',eid); db.session.commit()
    name=re.sub(r'[^A-Za-z0-9]+','-',sm['election']).strip('-') or 'election'
    return send_file(buf,mimetype='application/pdf',as_attachment=True,download_name=f'{name}-results.pdf')

@api.post('/admin/results/<int:eid>/approve')
@auth('admin',{'super_admin','chairman','results_officer'})
def approve_results(eid):
    e=Election.query.get_or_404(eid); d=request.get_json() or {}; action=d.get('action')
    if action not in {'verify','publish'}: return jsonify(error='Action must be verify or publish'),400
    if action=='verify' and e.status!='results_pending_verification': return jsonify(error='Election is not pending verification'),409
    if action=='publish' and e.status!='results_pending_verification': return jsonify(error='Results must be verified before publication'),409
    if action=='publish' and not ResultApproval.query.filter_by(election_id=eid,action='verify').first(): return jsonify(error='An authorised verification approval is required before publication'),409
    db.session.add(ResultApproval(election_id=eid,admin_id=int(request.identity['sub']),action=action,note=d.get('note')))
    if action=='publish': e.status='results_published'; e.results_published_at=now()
    audit('admin',int(request.identity['sub']),'results_'+action,'election',eid); db.session.commit()
    return jsonify(status=e.status)

@api.get('/results/<int:eid>')
def public_results(eid):
    e=Election.query.get_or_404(eid)
    if e.status!='results_published': return jsonify(error='Results have not been published'),403
    return jsonify(election=e.title,valid_ballots=Ballot.query.filter_by(election_id=eid).count(),results=tally(eid),positions=grouped_results(eid),summary=results_summary(eid),published_at=e.results_published_at.isoformat() if e.results_published_at else None)

@api.get('/admin/audit')
@auth('admin',{'super_admin','auditor'})
def audit_records():
    logs=AuditLog.query.order_by(AuditLog.created_at.desc()).limit(500).all()
    return jsonify(logs=[{'id':x.id,'actor_type':x.actor_type,'actor_id':x.actor_id,'action':x.action,'target_type':x.target_type,'target_id':x.target_id,'details':x.details,'created_at':x.created_at.isoformat()} for x in logs])

@api.get('/photos/<int:cid>')
def candidate_photo(cid):
    row=CandidatePhoto.query.filter_by(candidate_id=cid).first_or_404()
    resp=send_file(io.BytesIO(row.data),mimetype=row.mime); resp.headers['Cache-Control']='public, max-age=86400'; return resp

@api.get('/uploads/<path:name>')
def uploaded_file(name): return send_from_directory(current_app.config['UPLOAD_FOLDER'],name)
