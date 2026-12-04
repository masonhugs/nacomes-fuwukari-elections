import io
import pytest
from argon2 import PasswordHasher
from openpyxl import Workbook
from app import create_app, db
from app.models import Admin, Student, Election, Position

@pytest.fixture()
def client(tmp_path):
    app=create_app({'TESTING':True,'SQLALCHEMY_DATABASE_URI':'sqlite:///:memory:','JWT_SECRET':'t','SECRET_KEY':'t','RATELIMIT_ENABLED':False,'UPLOAD_FOLDER':str(tmp_path)})
    with app.app_context():
        db.create_all(); ph=PasswordHasher()
        db.session.add_all([Admin(email='boss@x.edu',password_hash=ph.hash('secret1'),role='super_admin')])
        e=Election(title='T',status='upcoming'); db.session.add(e); db.session.flush(); db.session.add(Position(election_id=e.id,title='President')); db.session.commit()
    with app.test_client() as c: yield c
    with app.app_context(): db.drop_all()

def login(c): return {'Authorization':'Bearer '+c.post('/api/admin/login',json={'email':'boss@x.edu','password':'secret1'}).json['token']}

def xlsx(rows):
    wb=Workbook(); ws=wb.active; [ws.append(r) for r in rows]; b=io.BytesIO(); wb.save(b); b.seek(0); return b

def test_excel_and_csv_import(client):
    h=login(client)
    b=xlsx([['Matric Number','Full Name','Department','Level'],[20240001,'Ada Obi','CE',300.0],['S2','Bola','CE','400'],['S3','','CE','100']])
    r=client.post('/api/admin/students/import',data={'file':(b,'reg.xlsx')},headers=h,content_type='multipart/form-data'); assert r.status_code==200
    assert (r.json['created'],r.json['skipped'])==(2,1)
    r=client.post('/api/admin/students/import',data={'file':(io.BytesIO(b'school_id,full_name,department,level\nS2,Bola New,CE,400\n'),'r.csv')},headers=h,content_type='multipart/form-data')
    assert r.json['updated']==1
    assert client.post('/api/admin/students/import',data={'file':(io.BytesIO(b'x'),'r.pdf')},headers=h,content_type='multipart/form-data').status_code==400

def test_candidate_flow_photo_and_start(client):
    h=login(client)
    client.post('/api/admin/students/import',data={'file':(xlsx([['school_id','full_name','department','level'],['S1','Cand','CE','300']]),'r.xlsx')},headers=h,content_type='multipart/form-data')
    assert client.post('/api/admin/elections/1/start',json={'duration_minutes':5},headers=h).status_code==409      # no approved candidate yet
    pid=client.get('/api/elections/active').json['election']['positions'][0]['id']
    c=client.post('/api/admin/candidates',json={'school_id':'S1','position_id':pid,'manifesto':'Vote me'},headers=h); assert c.status_code==201
    cid=c.json['candidate']['id']
    assert client.post('/api/admin/candidates',json={'school_id':'S1','position_id':pid,'manifesto':'again'},headers=h).status_code==409
    png=b'\x89PNG\r\n\x1a\n'+b'0'*20
    assert client.post(f'/api/admin/candidates/{cid}/photo',data={'photo':(io.BytesIO(png),'a.png')},headers=h,content_type='multipart/form-data').status_code==200
    assert client.post(f'/api/admin/candidates/{cid}/photo',data={'photo':(io.BytesIO(b'notimage'),'a.png')},headers=h,content_type='multipart/form-data').status_code==400
    assert client.post(f'/api/admin/candidates/{cid}/review',json={'status':'approved'},headers=h).status_code==200
    assert client.post('/api/admin/elections/1/start',json={'duration_minutes':5},headers=h).status_code==200
    assert client.delete(f'/api/admin/candidates/{cid}',headers=h).status_code==403                             # locked once voting starts
    assert client.get('/api/admin/me',headers=h).json['admin']['role']=='super_admin'

def test_student_account_reset(client):
    h=login(client)
    client.post('/api/admin/students/import',data={'file':(xlsx([['school_id','full_name','department','level'],['S9','Stu','CE','100']]),'r.xlsx')},headers=h,content_type='multipart/form-data')
    assert client.post('/api/student/register',json={'school_id':'S9','password':'LongPassword!123'}).status_code==201
    sid=client.get('/api/admin/students',headers=h).json['students'][0]['id']
    assert client.post(f'/api/admin/students/{sid}/reset-account',headers=h).status_code==200
    assert client.post('/api/student/register',json={'school_id':'S9','password':'NewPassword!1234'}).status_code==201

def test_first_run_setup_status_and_db_photo(client):
    assert client.get('/api/admin/setup-status').json['needs_setup'] is False      # fixture already has an admin
    h=login(client)
    client.post('/api/admin/students/import',data={'file':(xlsx([['school_id','full_name','department','level'],['S1','Cand','CE','300']]),'r.xlsx')},headers=h,content_type='multipart/form-data')
    pid=client.get('/api/elections/active').json['election']['positions'][0]['id']
    cid=client.post('/api/admin/candidates',json={'school_id':'S1','position_id':pid,'manifesto':'m'},headers=h).json['candidate']['id']
    png=b'\x89PNG\r\n\x1a\n'+b'0'*20
    r=client.post(f'/api/admin/candidates/{cid}/photo',data={'photo':(io.BytesIO(png),'a.png')},headers=h,content_type='multipart/form-data')
    assert r.json['candidate']['photo_url'].startswith(f'/photos/{cid}')
    got=client.get(f'/api/photos/{cid}'); assert got.status_code==200 and got.data==png and got.mimetype=='image/png'
    assert client.delete(f'/api/admin/candidates/{cid}',headers=h).status_code==200
    assert client.get(f'/api/photos/{cid}').status_code==404

def test_generated_secrets_are_stable():
    from app import ensure_secrets
    app=create_app({'SQLALCHEMY_DATABASE_URI':'sqlite:///:memory:','RATELIMIT_ENABLED':False})
    with app.app_context():
        db.create_all(); ensure_secrets(app); k=app.config['JWT_SECRET']
        assert k!='dev-only-change-me-too' and len(k)>=40
        app.config['JWT_SECRET']='dev-only-change-me-too'; ensure_secrets(app); assert app.config['JWT_SECRET']==k


def test_candidate_id_lookup_then_edit(client):
    h=login(client)
    client.post('/api/admin/students/import',data={'file':(xlsx([['school_id','full_name','department','level'],['S1','Cand','CE','300']]),'r.xlsx')},headers=h,content_type='multipart/form-data')
    pid=client.get('/api/elections/active').json['election']['positions'][0]['id']
    assert client.get('/api/admin/candidates/lookup?school_id=NOPE',headers=h).status_code==404          # unregistered ID is rejected
    assert client.get('/api/admin/candidates/lookup',headers=h).status_code==404
    assert client.post('/api/admin/candidates',json={'school_id':'NOPE','position_id':pid,'manifesto':'x'},headers=h).status_code==400
    r=client.get('/api/admin/candidates/lookup?school_id= S1 &election_id=1',headers=h); assert r.status_code==200
    assert r.json['student']['full_name']=='Cand' and r.json['candidacies']==[]
    cid=client.post('/api/admin/candidates',json={'school_id':' S1 ','position_id':pid,'manifesto':'Vote me'},headers=h).json['candidate']['id']
    assert client.get('/api/admin/candidates/lookup?school_id=S1&election_id=1',headers=h).json['candidacies'][0]['id']==cid
    client.post(f'/api/admin/candidates/{cid}/review',json={'status':'approved'},headers=h)
    assert client.patch(f'/api/admin/candidates/{cid}',json={'manifesto':'   '},headers=h).status_code==400
    r=client.patch(f'/api/admin/candidates/{cid}',json={'manifesto':'New plan'},headers=h); assert r.status_code==200
    assert r.json['candidate']['manifesto']=='New plan' and r.json['candidate']['status']=='pending_review'   # needs re-approval
    assert client.patch('/api/admin/candidates/999',json={'manifesto':'x'},headers=h).status_code==404
