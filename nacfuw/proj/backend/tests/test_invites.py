from datetime import datetime, timedelta, timezone
import pytest
from argon2 import PasswordHasher
from app import create_app, db
from app.models import Admin, AdminInvite

@pytest.fixture()
def client():
    app=create_app({'TESTING':True,'SQLALCHEMY_DATABASE_URI':'sqlite:///:memory:','JWT_SECRET':'t','SECRET_KEY':'t','RATELIMIT_ENABLED':False})
    with app.app_context():
        db.create_all()
        db.session.add_all([Admin(email='boss@x.edu',password_hash=PasswordHasher().hash('secret1'),role='super_admin'),
                            Admin(email='staff@x.edu',password_hash=PasswordHasher().hash('secret2'),role='officer')]); db.session.commit()
    with app.test_client() as c: yield c
    with app.app_context(): db.drop_all()

def login(c,email,pw): return {'Authorization':'Bearer '+c.post('/api/admin/login',json={'email':email,'password':pw}).json['token']}
def token_of(url): return url.split('invite=')[1]

def test_only_super_admin_can_invite(client):
    r=client.post('/api/admin/invites',json={'email':'new@x.edu'},headers=login(client,'staff@x.edu','secret2')); assert r.status_code==403
    assert client.post('/api/admin/invites',json={'email':'new@x.edu'}).status_code==401

def test_invite_to_account_flow_and_one_time_use(client):
    h=login(client,'boss@x.edu','secret1')
    r=client.post('/api/admin/invites',json={'email':'New@X.edu','role':'secretary'},headers=h); assert r.status_code==201
    tok=token_of(r.json['invite_url']); assert r.json['invite']['status']=='pending'
    assert client.get('/api/admin/invite/'+tok).json['email']=='new@x.edu'
    assert client.post('/api/admin/invite/accept',json={'token':tok,'password':'12345'}).status_code==400      # 5 chars: too short
    ok=client.post('/api/admin/invite/accept',json={'token':tok,'password':'123456','email':'attacker@x.edu'}); assert ok.status_code==201
    assert ok.json['admin']=={'email':'new@x.edu','role':'secretary'}                                         # email is bound to the invite
    assert client.post('/api/admin/login',json={'email':'new@x.edu','password':'123456'}).status_code==200
    assert client.post('/api/admin/invite/accept',json={'token':tok,'password':'abcdef'}).status_code==404    # link is single use
    assert client.get('/api/admin/invite/'+tok).status_code==404
    assert client.post('/api/admin/login',json={'email':'attacker@x.edu','password':'123456'}).status_code==401

def test_new_invite_replaces_old_and_revoke_works(client):
    h=login(client,'boss@x.edu','secret1')
    t1=token_of(client.post('/api/admin/invites',json={'email':'a@x.edu'},headers=h).json['invite_url'])
    r2=client.post('/api/admin/invites',json={'email':'a@x.edu'},headers=h); t2=token_of(r2.json['invite_url'])
    assert client.get('/api/admin/invite/'+t1).status_code==404 and client.get('/api/admin/invite/'+t2).status_code==200
    assert client.delete(f"/api/admin/invites/{r2.json['invite']['id']}",headers=h).status_code==200
    assert client.get('/api/admin/invite/'+t2).status_code==404

def test_expired_invite_and_duplicate_email(client):
    h=login(client,'boss@x.edu','secret1')
    assert client.post('/api/admin/invites',json={'email':'staff@x.edu'},headers=h).status_code==409
    assert client.post('/api/admin/invites',json={'email':'not-an-email'},headers=h).status_code==400
    assert client.post('/api/admin/invites',json={'email':'z@x.edu','role':'root'},headers=h).status_code==400
    tok=token_of(client.post('/api/admin/invites',json={'email':'late@x.edu'},headers=h).json['invite_url'])
    with client.application.app_context():
        i=AdminInvite.query.filter_by(email='late@x.edu').first(); i.expires_at=datetime.now(timezone.utc)-timedelta(minutes=1); db.session.commit()
    assert client.post('/api/admin/invite/accept',json={'token':tok,'password':'123456'}).status_code==404
    listed=client.get('/api/admin/invites',headers=h).json['invites']; assert any(i['email']=='late@x.edu' and i['status']=='expired' for i in listed)

def test_bootstrap_allows_six_chars_then_closes():
    app=create_app({'TESTING':True,'SQLALCHEMY_DATABASE_URI':'sqlite:///:memory:','JWT_SECRET':'t','SECRET_KEY':'t','RATELIMIT_ENABLED':False})
    with app.app_context(): db.create_all()
    c=app.test_client()
    assert c.post('/api/admin/bootstrap',json={'email':'first@x.edu','password':'12345'}).status_code==400
    assert c.post('/api/admin/bootstrap',json={'email':'first@x.edu','password':'123456'}).status_code==201
    assert c.post('/api/admin/bootstrap',json={'email':'second@x.edu','password':'123456'}).status_code==403
