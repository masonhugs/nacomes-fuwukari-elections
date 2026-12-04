from datetime import datetime, timedelta, timezone
import pytest
from argon2 import PasswordHasher
from app import create_app, db
from app.models import Admin, Student, StudentAccount, Election, Position, Candidate

@pytest.fixture()
def client():
    app=create_app({'TESTING':True,'SQLALCHEMY_DATABASE_URI':'sqlite:///:memory:','JWT_SECRET':'t','SECRET_KEY':'t','RATELIMIT_ENABLED':False})
    with app.app_context():
        db.create_all(); ph=PasswordHasher()
        db.session.add_all([Admin(email='boss@x.edu',password_hash=ph.hash('secret1'),role='super_admin'),Admin(email='staff@x.edu',password_hash=ph.hash('secret2'),role='officer')])
        s=Student(school_id='S1',full_name='Cand One',department='CE',level='300'); db.session.add(s); db.session.flush()
        e=Election(title='Test',status='ready'); db.session.add(e); db.session.flush()
        p=Position(election_id=e.id,title='President'); db.session.add(p); db.session.flush()
        db.session.add(Candidate(election_id=e.id,position_id=p.id,student_id=s.id,manifesto='m',status='approved')); db.session.commit()
    with app.test_client() as c: yield c
    with app.app_context(): db.drop_all()

def login(c,e,p): return {'Authorization':'Bearer '+c.post('/api/admin/login',json={'email':e,'password':p}).json['token']}

def test_start_sets_countdown_and_auto_closes(client):
    h=login(client,'boss@x.edu','secret1')
    assert client.post('/api/admin/elections/1/start',json={'duration_minutes':0},headers=h).status_code==400
    r=client.post('/api/admin/elections/1/start',json={'duration_minutes':30},headers=h); assert r.status_code==200
    assert r.json['election']['status']=='voting_ongoing' and 1700<r.json['election']['seconds_remaining']<=1800
    assert client.get('/api/admin/results/1',headers=h).status_code==403           # hidden while voting
    with client.application.app_context():
        e=db.session.get(Election,1); e.voting_closes=datetime.now(timezone.utc)-timedelta(seconds=1); db.session.commit()
    assert client.get('/api/elections/active').json['election']['status']=='voting_closed'   # closed by itself
    res=client.get('/api/admin/results/1',headers=h); assert res.status_code==200 and res.json['positions'][0]['position']=='President'
    pdf=client.get('/api/admin/results/1/pdf',headers=h); assert pdf.status_code==200 and pdf.data[:4]==b'%PDF'

def test_extend(client):
    h=login(client,'boss@x.edu','secret1'); client.post('/api/admin/elections/1/start',json={'duration_minutes':10},headers=h)
    r=client.post('/api/admin/elections/1/extend',json={'minutes':20},headers=h); assert r.json['election']['seconds_remaining']>1500

def test_only_chairman_or_super_can_start(client):
    assert client.post('/api/admin/elections/1/start',json={'duration_minutes':5},headers=login(client,'staff@x.edu','secret2')).status_code==403

def test_deactivated_admin_locked_out_immediately_and_guards(client):
    h=login(client,'boss@x.edu','secret1'); sh=login(client,'staff@x.edu','secret2')
    assert client.get('/api/admin/dashboard',headers=sh).status_code==200
    assert client.patch('/api/admin/admins/2',json={'active':False},headers=h).status_code==200
    assert client.get('/api/admin/dashboard',headers=sh).status_code==401                      # old token dead
    assert client.post('/api/admin/login',json={'email':'staff@x.edu','password':'secret2'}).status_code==401
    assert client.patch('/api/admin/admins/1',json={'active':False},headers=h).status_code==409  # cannot remove yourself
    assert client.patch('/api/admin/admins/2',json={'active':True,'role':'chairman'},headers=h).json['admin']['role']=='chairman'

def test_new_term_and_transfer(client):
    h=login(client,'boss@x.edu','secret1')
    r=client.post('/api/admin/admins/new-term',json={'confirm':True},headers=h); assert r.json['count']==1
    client.patch('/api/admin/admins/2',json={'active':True},headers=h)
    t=client.post('/api/admin/admins/transfer',json={'admin_id':2},headers=h); assert t.status_code==200
    assert client.get('/api/admin/admins',headers=h).status_code==401                           # old super admin handed over and is out
    assert client.get('/api/admin/admins',headers=login(client,'staff@x.edu','secret2')).status_code==200

def test_bulk_invites(client):
    h=login(client,'boss@x.edu','secret1')
    r=client.post('/api/admin/invites/bulk',json={'emails':'a@x.edu, b@x.edu\nstaff@x.edu bad','role':'secretary'},headers=h)
    assert r.status_code==201; res={x['email']:x for x in r.json['results']}
    assert 'invite_url' in res['a@x.edu'] and 'invite_url' in res['b@x.edu'] and 'error' in res['staff@x.edu'] and 'error' in res['bad']
