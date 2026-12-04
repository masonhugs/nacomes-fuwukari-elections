import pytest
from app import create_app, db
from app.models import Student, StudentAccount, Election, Position, Candidate
from argon2 import PasswordHasher

@pytest.fixture()
def client():
    app=create_app({'TESTING':True,'SQLALCHEMY_DATABASE_URI':'sqlite:///:memory:','JWT_SECRET':'test-secret','SECRET_KEY':'test-secret','RATELIMIT_ENABLED':False})
    with app.app_context(): db.create_all()
    with app.test_client() as c: yield c
    with app.app_context(): db.drop_all()

def test_registration_and_duplicate(client):
    with client.application.app_context():
        db.session.add(Student(school_id='STU1',full_name='Test Student',department='Computer Engineering',level='300')); db.session.commit()
    r=client.post('/api/student/register',json={'school_id':'UNKNOWN','password':'LongPassword!123'}); assert r.status_code==404
    r=client.post('/api/student/register',json={'school_id':'STU1','password':'LongPassword!123'}); assert r.status_code==201
    r=client.post('/api/student/register',json={'school_id':'STU1','password':'LongPassword!123'}); assert r.status_code==409

def test_ballot_requires_open_election_and_one_time_entitlement(client):
    with client.application.app_context():
        s=Student(school_id='STU2',full_name='Student Two',department='Engineering',level='300'); db.session.add(s); db.session.flush()
        s.account=StudentAccount(password_hash=PasswordHasher().hash('LongPassword!123'))
        e=Election(title='Test Election',status='voting_ongoing'); db.session.add(e); db.session.flush()
        p=Position(election_id=e.id,title='President',allow_abstention=False); db.session.add(p); db.session.flush()
        c=Candidate(election_id=e.id,position_id=p.id,student_id=s.id,manifesto='Test',status='approved'); db.session.add(c); db.session.commit(); sid=s.id; eid=e.id; pid=p.id; cid=c.id
    login=client.post('/api/student/login',json={'school_id':'STU2','password':'LongPassword!123'}).json
    headers={'Authorization':'Bearer '+login['token']}
    body={'selections':[{'position_id':pid,'candidate_id':cid}]}
    first=client.post(f'/api/student/ballots/{eid}',json=body,headers=headers); assert first.status_code==201
    second=client.post(f'/api/student/ballots/{eid}',json=body,headers=headers); assert second.status_code==409

def test_elcom_announcement_published_to_student_dashboard(client):
    from app.models import Admin
    with client.application.app_context():
        s=Student(school_id='STU-NEWS',full_name='News Reader',department='Computer Engineering',level='300')
        a=Admin(email='secretary@example.edu',password_hash=PasswordHasher().hash('AdminPassword!12345'),role='secretary')
        db.session.add_all([s,a]); db.session.commit()
    admin_login=client.post('/api/admin/login',json={'email':'secretary@example.edu','password':'AdminPassword!12345'}).json
    admin_headers={'Authorization':'Bearer '+admin_login['token']}
    student_reg=client.post('/api/student/register',json={'school_id':'STU-NEWS','password':'StudentPassword!123'})
    assert student_reg.status_code==201
    student_login=client.post('/api/student/login',json={'school_id':'STU-NEWS','password':'StudentPassword!123'}).json
    student_headers={'Authorization':'Bearer '+student_login['token']}

    denied=client.post('/api/admin/announcements',json={'title':'Notice','body':'Hello'},headers=student_headers)
    assert denied.status_code==403
    posted=client.post('/api/admin/announcements',json={'title':'Election timetable','body':'Voting starts at 9 AM.'},headers=admin_headers)
    assert posted.status_code==201
    feed=client.get('/api/student/announcements',headers=student_headers)
    assert feed.status_code==200
    assert feed.json['announcements'][0]['title']=='Election timetable'
    assert feed.json['announcements'][0]['body']=='Voting starts at 9 AM.'
